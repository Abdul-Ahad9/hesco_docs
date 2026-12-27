"""Edits, one-page fitting and the web server. The AI is replaced by canned answers."""
import json
from pathlib import Path

import pytest

from hescodocs import library, llm, powers, writer
from hescodocs.models import HandReceipt, LabourReceipt, Noting

EX = Path(__file__).resolve().parent.parent / "examples"


@pytest.fixture
def noting():
    return Noting.model_validate(json.loads((EX / "noting_29670.json").read_text(encoding="utf-8"))).model_dump()


def E(op, path, text=""):
    return {"op": op, "path": path, "text": text, "why": ""}


def test_edits_use_original_positions(noting):
    noting["paragraphs_before"] = ["a", "b", "c"]
    new, bad = writer.apply_edits("noting", noting, [
        E("delete", "paragraphs_before.0"), E("insert_after", "paragraphs_before.1", "b2"),
        E("insert_after", "paragraphs_before.1", "b3"), E("replace", "paragraphs_before.2", "C"),
        E("insert_before", "paragraphs_before.0", "first"), E("append", "paragraphs_before", "last")])
    assert not bad and new["paragraphs_before"] == ["first", "b", "b2", "b3", "C", "last"]


def test_edits_in_the_table(noting):
    n = len(noting["sections"][0]["items"])
    new, bad = writer.apply_edits("noting", noting, [
        E("append", "sections.0.items", '{"description": "Pipe", "quantity": "2", "rate": "1,250/-"}'),
        E("replace", "sections.0.items.0.rate", "Rs. 900"), E("delete", "sections.1")])
    assert not bad and len(new["sections"]) == len(noting["sections"]) - 1
    assert new["sections"][0]["items"][n]["rate"] == 1250 and new["sections"][0]["items"][0]["rate"] == 900


@pytest.mark.parametrize("path", ["register_id", "sections.0.items.99.rate", "__class__", "sections.0.items.0.nope", "x.1"])
def test_wrong_places_are_refused(noting, path):
    new, bad = writer.apply_edits("noting", noting, [E("replace", path, "1")])
    assert bad and new == noting


def test_unknown_clause_is_refused(noting):
    assert writer.apply_edits("noting", noting, [E("replace", "clauses", "99.9")])[1]


def test_invented_figures_are_reported(noting):
    new, _ = writer.apply_edits("noting", noting, [E("append", "paragraphs_after", "Vide letter 7788, cost 1,200.")])
    assert "7788" in writer.new_figures("noting", noting, new, "")
    assert writer.new_figures("noting", noting, new, "letter 7788 cost 1200") == []


def test_fit_one_page(noting, monkeypatch):
    def shorter(job, prompt, schema, images=(), system=""):
        return schema(reply="ok", edits=[E("replace", "paragraphs_before.0", "Short.")])
    monkeypatch.setattr(llm, "ask", shorter)
    noting["paragraphs_before"], noting["paragraphs_after"] = ["x" * 900, "y" * 900], ["z" * 900]
    r = writer.fit_one_page(noting, lambda d: (2, 60) if len(d["paragraphs_before"][0]) > 50 else (1, 0))
    assert r["pages"] == 1 and r["data"]["paragraphs_before"][0] == "Short." and r["data"]["sections"] == noting["sections"]
    r = writer.fit_one_page(noting, lambda d: (2, 900))          # hopeless: says so, keeps the wording
    assert r["pages"] == 2 and "can’t fit" in r["reply"] and r["data"]["paragraphs_before"] == noting["paragraphs_before"]


@pytest.mark.parametrize("model", [Noting, LabourReceipt, HandReceipt, writer.Assist, writer.Review, writer.Draft])
def test_strict_schema(model):
    def walk(n):
        if isinstance(n, list):
            return [walk(x) for x in n]
        if isinstance(n, dict):
            assert "$ref" not in n or len(n) == 1
            if n.get("type") == "object":
                assert n["additionalProperties"] is False and set(n["required"]) == set(n["properties"])
            for v in n.values():
                walk(v)
    walk(llm.strict_schema(model))


@pytest.fixture
def client(tmp_path, monkeypatch):
    pytest.importorskip("httpx")
    from fastapi.testclient import TestClient

    import server
    from hescodocs import config
    monkeypatch.setattr(library, "OUT", tmp_path)
    monkeypatch.setattr(server, "OUT", tmp_path)
    monkeypatch.setattr(config, "FILE", tmp_path / "settings.json")
    monkeypatch.setattr(powers, "REGISTER_FILE", tmp_path / "register.json")
    monkeypatch.setattr(library, "docx_to_pdf", lambda p: (_ for _ in ()).throw(RuntimeError("no office")))
    monkeypatch.setenv("APP_PASSWORD", "secret")
    return TestClient(server.app)


def test_server(client, noting, tmp_path):
    assert client.get("/api/docs").status_code == 401 and client.get("/").status_code == 200
    assert client.post("/api/login", json={"password": "x"}).status_code == 403
    assert client.post("/api/login", json={"password": "secret"}).status_code == 200
    assert client.post("/api/settings", json={"changes": {}}, headers={"sec-fetch-site": "cross-site"}).status_code == 403
    r = client.post("/api/settings", json={"changes": {"openai_key": "sk-hidden", "evil": "x"}})
    assert r.json()["openai"] and "sk-hidden" not in r.text and "sk-hidden" not in client.get("/api/start").text
    d = client.post("/api/save", json={"kind": "noting", "data": noting}).json()["doc"]
    noting["subject"] = "CHANGED"
    assert client.post("/api/save", json={"kind": "noting", "data": noting, "doc_id": d["id"]}).json()["doc"]["id"] == d["id"]
    assert client.get("/api/docs").json()["total"] == 1 and len(client.get(f"/api/docs/{d['id']}/versions").json()) == 1
    assert client.get(f"/api/docs/{d['id']}/file/docx").content[:2] == b"PK"
    import io
    import zipfile
    names = zipfile.ZipFile(io.BytesIO(client.get("/api/backup").content)).namelist()
    assert not any("settings" in n or "secret" in n for n in names) and any(n.endswith(".docx") for n in names)
    assert client.get("/api/docs/..%2F..%2Fx/file/docx").status_code == 404

"""Run: python -m pytest tests"""
import datetime as dt
import json
from pathlib import Path

import pytest
from docx import Document

from hescodocs import DOC_TYPES, HandReceipt, LabourReceipt, Noting, extract, library, powers, wording
from hescodocs.money import amount_in_words, fmt, to_number

EX = Path(__file__).resolve().parent.parent / "examples"


def load(name):
    return json.loads((EX / f"{name}.json").read_text(encoding="utf-8"))


def text_of(path):
    d = Document(str(path))
    return "\n".join([p.text for p in d.paragraphs] + [c.text for t in d.tables for r in t.rows for c in r.cells])


@pytest.fixture
def out(tmp_path, monkeypatch):
    """A separate output folder, and no LibreOffice, to keep the tests quick."""
    monkeypatch.setattr(library, "find_soffice", lambda: None)
    monkeypatch.setattr("hescodocs.pdf.find_soffice", lambda: None)
    return tmp_path


def test_money():
    assert to_number(float("nan")) == 0 and to_number("Rs. 1,654/-") == 1654
    assert fmt(24810) == "24,810/-"
    assert amount_in_words(1654.999) == "Rupees One Thousand Six Hundred Fifty-Five Only"
    assert amount_in_words(10.5) == "Rupees Ten and Paisa Fifty Only"


# ---------------------------------------------------------------- labour receipt
def labour(rows, **kw):
    return LabourReceipt(**{**load("labour_24810"), "rows": rows, **kw})


def test_labour_table_when_needed(tmp_path):
    two = LabourReceipt(**load("labour_24810"))
    job = labour([{"description": "Cleaning", "unit": "Job", "labourers": 1, "days": 0, "rate": 5000}])
    assert two.has_table and not job.has_table and job.total == 5000
    assert labour(job.model_dump()["rows"], table="yes").has_table
    build = DOC_TYPES["labour"][2]
    t = text_of(build(two, tmp_path / "a.docx"))
    assert "as detailed below" in t and "04 Labourers × 02 Days" in t and "24,810/-" in t
    d = Document(str(build(job, tmp_path / "b.docx")))
    assert not d.tables and "detailed below" not in "".join(p.text for p in d.paragraphs)


def test_labour_units_and_period(tmp_path):
    m = labour([{"description": "Masonry", "unit": "Mason", "labourers": 2, "days": 1.5, "rate": 2500,
                 "period": "27.10.26"},
                {"description": "Pipe", "unit": "Rft", "labourers": 120, "days": 0, "rate": 25}])
    assert [r.quantity_text for r in m.rows] == ["02 Masons × 1.5 Days", "120 Rft"] and m.total == 10500
    head = [c.text for c in Document(str(DOC_TYPES["labour"][2](m, tmp_path / "a.docx"))).tables[0].rows[0].cells]
    assert "Period" in head


# ---------------------------------------------------------------- voucher
def entry(firm, amount, no="-", date="01.12.26"):
    return {"date": date, "cm_no": no, "firm": firm, "amount": amount}


def test_one_approval_many_vendors(tmp_path):
    m = HandReceipt(groups=[{"description": "Approval A", "entries": [entry("One", 10)]},
                            {"description": "", "entries": [entry("Two", 20)]},
                            {"description": "Approval B", "entries": [entry("Three", 30)]},
                            {"description": "approval a.", "entries": [entry("Four", 40)]}], subtotals=True)
    g = m.merged().groups
    assert [(x.description, len(x.entries)) for x in g] == [("Approval A", 3), ("Approval B", 1)]
    assert len(m.groups) == 4 and m.merged().total == m.total == 100
    d = Document(str(DOC_TYPES["voucher"][2](m, tmp_path / "v.docx")))
    rows = [[c.text for c in r.cells] for r in d.tables[0].rows]
    assert [r[0] for r in rows[1:4]] == ["1", "1", "1"]          # one merged S. No.
    assert [r[3] for r in rows[1:4]] == ["One", "Two", "Four"]
    assert rows[4][-1] == "70/-" and rows[-1][-1] == "100/-"
    assert "Signature of Payee" in "\n".join(p.text for p in d.paragraphs)


def test_voucher_checks(out):
    v = HandReceipt(**load("voucher_103480"))
    assert wording.check_voucher(v) == []
    library.save("voucher", v, out=out)
    assert any("Already claimed" in n for n in wording.check_voucher(v, library.claimed_bills(out=out)))
    g = HandReceipt(groups=[{"description": "A", "register_id": "x", "entries": [
        entry("Shop", 500, "7"), entry("Shop", 500, "7"), entry("", 5, date="32.13.26")]}])
    notes = " ".join(wording.check_voucher(g, approved={"x": 900}))
    for part in ("entered twice", "no vendor", "check the date", "more than the approved"):
        assert part in notes


# ---------------------------------------------------------------- noting wording
def test_starters_and_checks():
    for name, data in wording.STARTERS.items():
        assert any("to be filled in" in n for n in wording.check_noting(Noting(**data))), name
    for e in ("noting_29670", "noting_pump_16500"):
        assert wording.check_noting(Noting(**load(e))) == []
    d = load("noting_pump_16500")
    d["paragraphs_after"][0] = "We estimate the cost at Rs. 99,000/-. It can't wait. {TOTAL}"
    notes = " ".join(wording.check_noting(Noting(**d)))
    for part in ("99,000", "contractions", "undersigned", "{TOTAL}"):
        assert part in notes


def test_nice_case():
    assert wording.nice_case("APPROVAL FOR REPAIR OF 1 HP MOTOR AT FLAT NO. D-37, 132 KV COLONY, HESCO") == \
        "Approval for Repair of 1 HP Motor at Flat No. D-37, 132 KV Colony, HESCO"


def test_polish_keeps_figures():
    def ask(contents, schema, *_):
        return schema(texts=["The pump requires repair for {AMOUNT}.", "The cost is Rs. 9,000."])
    new, notes = extract.polish(["pump need repair of {AMOUNT}", "cost is Rs. 8,000"], ask=ask)
    assert new == ["The pump requires repair for {AMOUNT}.", "cost is Rs. 8,000"] and len(notes) == 1


# ---------------------------------------------------------------- saved documents
def test_save_edit_version_delete_restore(out):
    m = Noting(**load("noting_pump_16500"))
    a, err = library.save("noting", m, out=out)
    assert not err and a.docx and a.data["register_id"] and len(powers.load_register(out / "register.json")) == 1
    changed = a.model
    changed.lump_sum = 18000
    b, _ = library.save("noting", changed, a, out=out)
    assert b.id == a.id and b.created == a.created and not a.path.exists() and a.docx is None
    assert [d.id for d in library.list_docs(out=out)] == [a.id]
    reg = powers.load_register(out / "register.json")
    assert len(reg) == 1 and reg[0]["amount"] == 18000 and (out / reg[0]["file"]).exists()
    assert [v.amount for v in library.versions(b, out)] == [16500]
    assert library.copy_data(b)["register_id"] == ""
    library.delete(b, out)
    assert not library.list_docs(out=out)
    library.restore(library.list_trash(out)[0], out)
    assert library.get(a.id, out).amount == 18000 and not library.list_trash(out)


def test_documents_from_the_old_version(out):
    d = out / "2026-12-10"
    d.mkdir()
    old = load("noting_pump_16500")
    old["clause"] = old.pop("clauses")[0]
    (d / "NS_old.json").write_text(json.dumps(old))
    (d / "broken.json").write_text("{")
    docs = library.list_docs(out=out)
    assert len(docs) == 1 and docs[0].created.startswith("2026-12-10") and docs[0].data["clauses"] == ["3.2.1"]
    new, _ = library.save("noting", docs[0].model, docs[0], out=out)
    assert new.id == docs[0].id and new.path.parent == d


def test_drafts(out):
    library.save_draft("ab-labour", "labour", load("labour_24810"), out=out)
    assert library.list_drafts(out)[0]["amount"] == 24810
    library.drop_draft("ab-labour", out)
    assert library.list_drafts(out) == []


def test_register_survives_bad_date():
    e = {"approved": True, "approved_on": "NaT", "created": "2026-12-01T10:00:00"}
    assert powers.fy_of(e) == "2026-27" and powers.iso_date("NaT") is None
    assert powers.fiscal_year(dt.date(2026, 6, 30)) == "2025-26"

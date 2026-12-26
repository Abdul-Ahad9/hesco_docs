"""Saved documents: find, open, re-save, copy, delete and restore them, and keep unsaved drafts.

A document is three files with one name in output/<date>/: .json (the data, used to edit it again),
.docx and .pdf. Documents made before this module existed have the same files, so they are listed too.

    output/_versions/<id>/   the data of earlier versions of a document that was edited
    output/_trash/           deleted documents (move back with restore())
    output/_drafts/          work that was not saved yet
"""
from __future__ import annotations

import datetime as dt
import hashlib
import io
import json
import re
import shutil
import time
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional

from . import DOC_TYPES, powers
from .pdf import docx_to_pdf, find_soffice

OUT = Path(__file__).resolve().parent.parent / "output"
DRAFT_DAYS = 14
_cache: Dict[str, tuple] = {}


@dataclass
class Doc:
    id: str
    kind: str
    path: Path            # the .json file
    title: str
    amount: float
    created: str          # ISO date and time
    updated: str
    data: dict

    @property
    def docx(self) -> Optional[Path]:
        p = self.path.with_suffix(".docx")
        return p if p.exists() else None

    @property
    def pdf(self) -> Optional[Path]:
        p = self.path.with_suffix(".pdf")
        return p if p.exists() else None

    @property
    def model(self):
        return DOC_TYPES[self.kind][1].model_validate(self.data)

    @property
    def search_text(self) -> str:
        return (json.dumps(self.data, ensure_ascii=False) + f" {self.title} {self.path.stem} "
                f"{self.amount:.0f} {self.amount:,.0f}").lower()


def guess_kind(data: dict) -> Optional[str]:
    if not isinstance(data, dict):
        return None
    if "receiver_name" in data:
        return "labour"
    if "groups" in data:
        return "voucher"
    if "subject" in data:
        return "noting"
    return None


def title_of(kind: str, m) -> str:
    if kind == "noting":
        return m.subject.strip() or "Noting without subject"
    if kind == "labour":
        return f"{m.receiver_name.strip() or 'No name'}: {m.work_text.strip() or 'labour charges'}"
    names = [g.description.strip() for g in m.groups if g.description.strip()]
    more = f" (+{len(names) - 1} more)" if len(names) > 1 else ""
    return (names[0] + more) if names else "Voucher without approvals"


def _read(path: Path) -> Optional[Doc]:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        kind = guess_kind(raw)
        if not kind:
            return None
        meta = raw.pop("_doc", None) or {}
        m = DOC_TYPES[kind][1].model_validate(raw)
    except (OSError, ValueError):
        return None                        # a damaged file must not break the whole list
    saved = dt.datetime.fromtimestamp(path.stat().st_mtime).isoformat(timespec="seconds")
    # older documents don't say when they were made, but their folder is named after the day
    day = path.parent.name if re.fullmatch(r"\d{4}-\d{2}-\d{2}", path.parent.name) else ""
    created = meta.get("created") or (f"{day}T00:00:00" if day else saved)
    return Doc(id=meta.get("id") or hashlib.sha1(f"{path.parent.name}/{path.name}".encode()).hexdigest()[:12],
               kind=kind, path=path, title=title_of(kind, m), amount=m.total,
               created=created, updated=meta.get("updated") or saved, data=m.model_dump())


def _scan(folder: Path, pattern: str) -> List[Doc]:
    docs = []
    for p in folder.glob(pattern):
        stat = p.stat()
        key, sig = str(p), (stat.st_mtime_ns, stat.st_size)
        if key not in _cache or _cache[key][0] != sig:
            _cache[key] = (sig, _read(p))
        if _cache[key][1]:
            docs.append(_cache[key][1])
    return sorted(docs, key=lambda d: d.updated, reverse=True)


def list_docs(kind: str | None = None, out: Path | None = None) -> List[Doc]:
    """Newest first."""
    return [d for d in _scan(out or OUT, "[0-9]*/*.json") if kind in (None, d.kind)]


def get(doc_id: str, out: Path | None = None) -> Optional[Doc]:
    return next((d for d in list_docs(out=out) if d.id == doc_id), None)


# ---------------------------------------------------------------- saving
def _slug(text, n=40):
    return re.sub(r"[^A-Za-z0-9]+", "_", text or "").strip("_")[:n].rstrip("_") or "doc"


def file_name(kind: str, m) -> str:
    if kind == "noting":
        return f"NS_{_slug(m.subject)}_{int(m.total)}"
    if kind == "labour":
        return f"{_slug(m.receiver_name, 20)}_payment_receipt_{int(m.total)}"
    payee = re.sub(r"^(Mr|Mrs|Ms)\.?\s*", "", m.pay_by_me.split("/")[0])
    return f"FS_{_slug(payee, 20)}_{int(m.total)}"


def _files(json_path: Path) -> List[Path]:
    return [p for p in (json_path.with_suffix(s) for s in (".json", ".docx", ".pdf")) if p.exists()]


def save(kind: str, m, existing: Doc | None = None, out: Path | None = None):
    """Make DOCX + PDF + data. With `existing`, that document is replaced and its earlier data is kept
    as a version. -> (Doc, PDF error text or '')."""
    out = out or OUT
    now = dt.datetime.now()
    folder = existing.path.parent if existing else out / now.date().isoformat()
    folder.mkdir(parents=True, exist_ok=True)
    base = folder / f"{file_name(kind, m)}_{now:%Y%m%d-%H%M%S}"
    n = 2
    while base.with_suffix(".json").exists():
        base = base.with_name(f"{base.name.split('~')[0]}~{n}")
        n += 1
    m = m.model_copy(deep=True)
    docx = DOC_TYPES[kind][2](m, base.with_suffix(".docx"))
    error = ""
    if find_soffice():
        try:
            docx_to_pdf(docx)
        except Exception as e:             # the DOCX is still good: keep it and say what happened
            error = str(e)
    if kind == "noting":
        book = powers.load_book()
        auth = powers.approver(book, m.clause_parts(), m.authority, m.register_id)
        m.register_id = powers.record(
            m.register_id, parts=m.clause_parts(), authority=getattr(auth, "id", ""), amount=m.total,
            subject=m.subject, file=docx.relative_to(out).as_posix(), path=out / "register.json")
    stamp = now.isoformat(timespec="seconds")
    doc_id = existing.id if existing else hashlib.sha1(f"{base}{time.time_ns()}".encode()).hexdigest()[:12]
    meta = {"id": doc_id, "kind": kind, "created": existing.created if existing else stamp, "updated": stamp}
    base.with_suffix(".json").write_text(
        json.dumps({**m.model_dump(), "_doc": meta}, indent=2, ensure_ascii=False), encoding="utf-8")
    if existing:
        keep = out / "_versions" / existing.id
        keep.mkdir(parents=True, exist_ok=True)
        old = existing.path
        if old.exists():
            shutil.copy(old, keep / (re.sub(r"[^0-9]", "", existing.updated) + ".json"))
        for p in _files(old):
            p.unlink()
    return _read(base.with_suffix(".json")), error


def versions(doc: Doc, out: Path | None = None) -> List[Doc]:
    """Earlier versions, newest first."""
    return _scan((out or OUT) / "_versions" / doc.id, "*.json")


def rebuild(doc: Doc, out: Path | None = None) -> str:
    """Make missing DOCX / PDF files again from the data. -> error text or ''."""
    docx = doc.docx or DOC_TYPES[doc.kind][2](doc.model, doc.path.with_suffix(".docx"))
    if not find_soffice():
        return "LibreOffice is not installed, so only the DOCX can be made."
    try:
        docx_to_pdf(docx)
        return ""
    except Exception as e:
        return str(e)


def copy_data(doc: Doc) -> dict:
    """Data for a new document based on an old one. The copy is a separate case: it gets its own
    register entry, and the numbers and dates of the old one are left out."""
    d = json.loads(json.dumps(doc.data))
    if doc.kind == "noting":
        d["register_id"] = ""
    elif doc.kind == "labour":
        d["date"] = ""
    else:
        d["voucher_no"] = d["dated"] = ""
    return d


# ---------------------------------------------------------------- delete / restore
def delete(doc: Doc, out: Path | None = None) -> None:
    trash = (out or OUT) / "_trash" / f"{doc.path.parent.name}__{doc.id}"
    trash.mkdir(parents=True, exist_ok=True)
    for p in _files(doc.path):
        shutil.move(str(p), str(trash / p.name))


def list_trash(out: Path | None = None) -> List[Doc]:
    return _scan((out or OUT) / "_trash", "*/*.json")


def restore(doc: Doc, out: Path | None = None) -> None:
    folder = (out or OUT) / doc.path.parent.name.split("__")[0]
    folder.mkdir(parents=True, exist_ok=True)
    for p in _files(doc.path):
        shutil.move(str(p), str(folder / p.name))


def make_zip(docs: List[Doc]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for d in docs:
            for p in _files(d.path):
                z.write(p, f"{d.path.parent.name}/{p.name}")
    return buf.getvalue()


# ---------------------------------------------------------------- drafts (unsaved work)
def _draft_path(key: str, out: Path | None) -> Path:
    return (out or OUT) / "_drafts" / f"{re.sub(r'[^A-Za-z0-9_-]', '', key)}.json"


def save_draft(key: str, kind: str, data: dict, doc_id: str = "", out: Path | None = None) -> None:
    p = _draft_path(key, out)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({"kind": kind, "data": data, "doc_id": doc_id,
                             "at": dt.datetime.now().isoformat(timespec="seconds")}, ensure_ascii=False),
                 encoding="utf-8")


def drop_draft(key: str, out: Path | None = None) -> None:
    _draft_path(key, out).unlink(missing_ok=True)


def list_drafts(out: Path | None = None) -> List[dict]:
    """Newest first; drafts older than DRAFT_DAYS are removed."""
    found = []
    for p in ((out or OUT) / "_drafts").glob("*.json"):
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
            if dt.datetime.now() - dt.datetime.fromisoformat(d["at"]) > dt.timedelta(days=DRAFT_DAYS):
                p.unlink()
                continue
            m = DOC_TYPES[d["kind"]][1].model_validate(d["data"])
        except (OSError, ValueError, KeyError):
            continue
        found.append({**d, "key": p.stem, "title": title_of(d["kind"], m), "amount": m.total})
    return sorted(found, key=lambda d: d["at"], reverse=True)


# ---------------------------------------------------------------- bills already claimed
def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", re.sub(r"\bm/s\b", "", (s or "").lower())).strip()


def bill_key(e: dict) -> Optional[tuple]:
    """Identity of a bill: firm + cash memo no.; without a memo no., firm + date + amount."""
    firm, no = _norm(e.get("firm", "")), _norm(str(e.get("cm_no", "")))
    if not firm:
        return None
    if no:
        return (firm.split(" ")[0], no, round(float(e.get("amount") or 0)))
    return (firm, _norm(e.get("date", "")), round(float(e.get("amount") or 0)))


def claimed_bills(exclude_id: str = "", out: Path | None = None) -> Dict[tuple, Doc]:
    """Every bill in the saved vouchers, to warn before one is claimed twice."""
    return {k: d for d in list_docs("voucher", out) if d.id != exclude_id
            for g in d.data["groups"] for e in g["entries"] if (k := bill_key(e))}

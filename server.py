"""HESCO Document Maker: web server.

Run:  uvicorn server:app --port 8501      (or run.sh / run_windows.bat)
"""
from __future__ import annotations

import datetime as dt
import hashlib
import hmac
import io
import json
import os
import re
import secrets
import tempfile
import threading
import time
import zipfile
from pathlib import Path
from typing import List

from fastapi import Body, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles

from hescodocs import DOC_TYPES, config

config.load_env()

from hescodocs import extract, info, library, llm, powers, wording, writer  # noqa: E402
from hescodocs.models import WORK_UNITS, WORKERS, HandReceipt, LabourReceipt  # noqa: E402
from hescodocs.pdf import docx_to_pdf, find_soffice  # noqa: E402

ROOT = Path(__file__).resolve().parent
WEB = ROOT / "web"
OUT = library.OUT
OUT.mkdir(exist_ok=True)
EXAMPLES = {"noting": "noting_29670", "labour": "labour_24810", "voucher": "voucher_103480"}
MAX_UPLOAD = 50 * 1024 * 1024

app = FastAPI(title="HESCO Document Maker", docs_url=None, redoc_url=None, openapi_url=None)
files_lock = threading.Lock()          # documents and register are plain files: one writer at a time
office = threading.Semaphore(2)        # LibreOffice is heavy: at most two conversions together


# ================================================================== errors and password
@app.exception_handler(llm.AIError)
async def ai_error(_, e):
    return JSONResponse({"detail": str(e)}, status_code=502)


def bad(text: str, code: int = 400):
    raise HTTPException(code, text)


def _secret() -> bytes:
    p = OUT / "_session_secret"
    if not p.exists():
        p.touch(mode=0o600)
        p.write_text(secrets.token_hex(32))
    return p.read_text().encode()


def _token(password: str) -> str:
    """Changes with the password, so a new password signs everybody out."""
    return hmac.new(_secret(), password.encode(), hashlib.sha256).hexdigest()


_tries: dict = {}


@app.middleware("http")
async def guard(request: Request, call_next):
    pw = os.environ.get("APP_PASSWORD", "")
    path = request.url.path
    if path.startswith("/api/") and path != "/api/login" and pw:
        if not hmac.compare_digest(request.cookies.get("hesco", "").encode(), _token(pw).encode()):
            return JSONResponse({"detail": "Please sign in."}, status_code=401)
    if request.method != "GET" and request.headers.get("sec-fetch-site", "same-origin") not in ("same-origin", "none"):
        return JSONResponse({"detail": "Request from another site refused."}, status_code=403)
    if int(request.headers.get("content-length") or 0) > MAX_UPLOAD:
        return JSONResponse({"detail": "These files are too large (50 MB at most)."}, status_code=413)
    resp = await call_next(request)
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["X-Frame-Options"] = "DENY"
    resp.headers["Referrer-Policy"] = "same-origin"
    resp.headers["Content-Security-Policy"] = ("default-src 'self'; img-src 'self' data: blob:; "
                                               "style-src 'self' 'unsafe-inline'; frame-ancestors 'none'")
    if path.startswith("/api/"):
        resp.headers["Cache-Control"] = "no-store"
    else:
        resp.headers["Cache-Control"] = "no-cache"
    return resp


@app.post("/api/login")
def login(request: Request, password: str = Body(embed=True)):
    who = request.headers.get("x-real-ip") or (request.client.host if request.client else "")
    now = time.time()
    recent = [t for t in _tries.get(who, []) if now - t < 300]
    if len(recent) >= 10:
        bad("Too many tries. Wait five minutes.", 429)
    pw = os.environ.get("APP_PASSWORD", "")
    if pw and not hmac.compare_digest(password.encode(), pw.encode()):
        _tries[who] = [*recent, now]
        bad("Wrong password.", 403)
    _tries.pop(who, None)
    resp = JSONResponse({"ok": True})
    resp.set_cookie("hesco", _token(pw), max_age=30 * 86400, httponly=True, samesite="strict",
                    secure=request.headers.get("x-forwarded-proto") == "https")
    return resp


# ================================================================== start
def _config() -> dict:
    return {"openai": bool(config.get("openai_key")), "gemini": bool(config.get("gemini_key")),
            "openai_model": config.get("openai_model"), "gemini_model": config.get("gemini_model"),
            "standing": config.get("standing"), "writer": llm.provider("write"), "scanner": llm.provider("scan"),
            "pdf": bool(find_soffice()), "password": bool(os.environ.get("APP_PASSWORD"))}


@app.get("/api/start")
def start():
    book = powers.load_book()
    return {
        "config": _config(), "starters": list(wording.STARTERS), "workers": WORKERS, "units": WORK_UNITS,
        "authorities": [{"id": a.id, "title": a.title, "level": a.book_level} for a in book.authorities],
        "clauses": [{"clause": c.clause, "nature": c.nature, "note": c.note,
                     "limits": {a.id: c.limit_text(a.id) for a in book.authorities},
                     "max": {k: (None if v == powers.FULL else v) for k, v in c.limits.items()},
                     "budget": "No limit" if c.yearly_budget is None else info.rs(c.yearly_budget)}
                    for c in book.clauses]}


def _model(kind: str, data: dict):
    if kind not in DOC_TYPES:
        bad("Unknown document type.")
    try:
        return DOC_TYPES[kind][1].model_validate(data)
    except ValueError:
        bad("The document has a field that can’t be read.")


def _opened(kind, data, doc=None, **more):
    data = _model(kind, data).model_dump()
    return {"kind": kind, "data": data, "doc": _summary(doc) if doc else None,
            "info": info.compute(kind, data, doc.id if doc else ""), **more}


@app.post("/api/new")
def new(kind: str = Body(), starter: str = Body("")):
    if starter == "example":
        data = json.loads((ROOT / "examples" / f"{EXAMPLES[kind]}.json").read_text(encoding="utf-8"))
    elif kind == "noting":
        data = wording.STARTERS.get(starter) or wording.STARTERS["General (blank)"]
    elif kind == "labour":
        data = LabourReceipt(receiver_name="", father_name="", work_text="", rows=[
            {"description": "Labour charges", "labourers": 1, "days": 1, "rate": 0}]).model_dump()
    else:
        data = HandReceipt(groups=[{"description": "", "entries": [
            {"date": "", "cm_no": "-", "firm": "", "amount": 0}]}]).model_dump()
    return _opened(kind, data)


# ================================================================== AI
def _pages_for_ai(name: str, mime: str, blob: bytes):
    """Word files are read as PDF."""
    ext = Path(name.lower()).suffix
    if ext in (".docx", ".doc"):
        with tempfile.TemporaryDirectory() as tmp, office:
            p = Path(tmp) / f"upload{ext}"
            p.write_bytes(blob)
            return docx_to_pdf(p).read_bytes(), "application/pdf"
    known = {".pdf": "application/pdf", ".heic": "image/heic", ".heif": "image/heif", ".png": "image/png",
             ".webp": "image/webp", ".jpg": "image/jpeg", ".jpeg": "image/jpeg"}
    if ext not in known and not (mime or "").startswith("image/"):
        bad(f"“{name}” can’t be read. Use photos, PDF or Word files.")
    return blob, known.get(ext, mime)


@app.post("/api/draft")
async def draft(kind: str = Form(), notes: str = Form(""), files: List[UploadFile] = File(default=[])):
    blobs = [(f.filename or "photo.jpg", f.content_type or "", await f.read()) for f in files]
    if not blobs and not notes.strip():
        bad("Add a photo or describe the case first.")
    if kind not in DOC_TYPES:
        bad("Unknown document type.")

    def work():
        images = [_pages_for_ai(*b) for b in blobs]
        data, warnings, transcript = extract.extract(kind, images, config.get("standing"), notes)
        data = data.model_dump()
        if kind == "noting":
            try:
                data, missing = writer.write_noting(data, "\n\n".join(x for x in (notes, transcript) if x.strip()))
                warnings += missing
            except llm.AIError as e:      # the reading is there: don't lose it because the writing failed
                warnings.insert(0, f"The page was read, but the wording was not improved: {e}")
        return _opened(kind, data, warnings=warnings)
    return await run_in_threadpool(work)


@app.post("/api/assist")
def assist(kind: str = Body(), data: dict = Body(), instruction: str = Body(max_length=6000),
           history: List[dict] = Body([]), focus: str = Body(""), pages: int = Body(0)):
    data = _model(kind, data).model_dump()
    talk = [{"who": str(h.get("who", "")), "text": str(h.get("text", ""))[:4000]} for h in history][-8:]
    return writer.assist(kind, data, instruction, talk, focus, pages)


@app.post("/api/rewrite")
def rewrite(data: dict = Body(), notes: str = Body("")):
    """Write the whole noting again from the facts in it."""
    data = _model("noting", data).model_dump()
    new_data, missing = writer.write_noting(data, notes)
    return {"reply": "I wrote the whole noting again from the same facts.", "edits": [], "base": data,
            "data": new_data, "warnings": missing}


@app.post("/api/review")
def review(kind: str = Body(), data: dict = Body(), pages: int = Body(0)):
    return writer.review(kind, _model(kind, data).model_dump(), pages)


@app.post("/api/fit")
def fit(data: dict = Body(embed=True)):
    if not find_soffice():
        bad("LibreOffice is needed to count the pages.")
    from hescodocs.noting import page_count

    def count(d):
        with office:
            return page_count(_model("noting", d))
    return writer.fit_one_page(_model("noting", data).model_dump(), count)


@app.post("/api/apply")
def apply(kind: str = Body(), data: dict = Body(), edits: List[dict] = Body()):
    """The document with only the ticked changes."""
    new_data, problems = writer.apply_edits(kind, _model(kind, data).model_dump(), edits)
    return {"data": new_data, "problems": problems}


# ================================================================== worked-out values and pages
@app.post("/api/compute")
def compute(kind: str = Body(), data: dict = Body(), doc_id: str = Body("")):
    return info.compute(kind, _model(kind, data).model_dump(), doc_id)


def _images(pdf: bytes, limit: int = 8) -> list:
    import base64

    import pypdfium2 as pdfium
    doc = pdfium.PdfDocument(pdf)
    out = []
    try:
        for i in range(min(len(doc), limit)):
            buf = io.BytesIO()
            doc[i].render(scale=1.8).to_pil().save(buf, "PNG", optimize=False)
            out.append("data:image/png;base64," + base64.b64encode(buf.getvalue()).decode())
    finally:
        doc.close()
    return out


@app.post("/api/pages")
def pages(kind: str = Body(), data: dict = Body(), images: bool = Body(False)):
    """How many pages it prints on and, if asked, how they look."""
    from pypdf import PdfReader
    if not find_soffice():
        return {"count": 0, "images": []}
    m = _model(kind, data)
    with tempfile.TemporaryDirectory() as tmp, office:
        pdf = docx_to_pdf(DOC_TYPES[kind][2](m, Path(tmp) / "p.docx")).read_bytes()
    return {"count": len(PdfReader(io.BytesIO(pdf)).pages), "images": _images(pdf) if images else []}


# ================================================================== saved documents
def _status() -> dict:
    return {e["id"]: "Approved" if e.get("approved") else "Pending" for e in powers.load_register()}


def _summary(d: library.Doc, status: dict | None = None) -> dict:
    return {"id": d.id, "kind": d.kind, "title": d.title, "amount": d.amount, "created": d.created,
            "updated": d.updated, "pdf": bool(d.pdf), "docx": bool(d.docx),
            "status": (status if status is not None else _status()).get(d.data.get("register_id") or "", "")
            if d.kind == "noting" else ""}


def _doc(doc_id: str) -> library.Doc:
    return library.get(doc_id) or bad("This document is no longer there.", 404)


@app.get("/api/docs")
def docs(q: str = "", kind: str = "", month: str = ""):
    everything, status, words = library.list_docs(), _status(), q.lower().split()
    shown = [d for d in everything if (not kind or d.kind == kind) and d.created.startswith(month)
             and all(w in d.search_text for w in words)]
    return {"docs": [_summary(d, status) for d in shown], "total": len(everything),
            "months": sorted({d.created[:7] for d in everything}, reverse=True),
            "deleted": [_summary(d, status) | {"key": d.path.parent.name} for d in library.list_trash()],
            "drafts": [{k: d[k] for k in ("key", "kind", "title", "amount", "at")} for d in library.list_drafts()]}


@app.get("/api/docs/{doc_id}")
def open_doc(doc_id: str, version: str = "", copy: bool = False):
    d = _doc(doc_id)
    if copy:
        return _opened(d.kind, library.copy_data(d))
    if version:
        v = next((v for v in library.versions(d) if v.path.stem == version), None) or bad("No such version.", 404)
        return _opened(d.kind, v.data, d)
    return _opened(d.kind, d.data, d)


@app.get("/api/docs/{doc_id}/versions")
def doc_versions(doc_id: str):
    return [{"key": v.path.stem, "updated": v.updated, "amount": v.amount} for v in library.versions(_doc(doc_id))]


@app.get("/api/docs/{doc_id}/file/{what}")
def doc_file(doc_id: str, what: str):
    d = _doc(doc_id)
    if what not in ("pdf", "docx", "json"):
        bad("Unknown file.", 404)
    p = d.path if what == "json" else getattr(d, what)
    if p is None:                         # e.g. made while LibreOffice was missing
        with files_lock, office:
            err = library.rebuild(d)
        p = getattr(d, what) or bad(err or "The file could not be made.", 500)
    return FileResponse(p, filename=p.name, content_disposition_type="attachment",
                        media_type="application/octet-stream")


@app.post("/api/save")
def save(kind: str = Body(), data: dict = Body(), doc_id: str = Body(""), draft: str = Body("")):
    m = _model(kind, data)
    old = library.get(doc_id) if doc_id else None
    with files_lock, office:
        d, err = library.save(kind, m, old)
    if draft:
        library.drop_draft(draft)
    return _opened(kind, d.data, d, error=err)


@app.post("/api/docs/{doc_id}/delete")
def delete(doc_id: str):
    with files_lock:
        library.delete(_doc(doc_id))
    return {"ok": True}


@app.post("/api/restore")
def restore(key: str = Body(embed=True)):
    with files_lock:
        d = next((d for d in library.list_trash() if d.path.parent.name == key), None) or bad("Not found.", 404)
        library.restore(d)
    return {"ok": True}


@app.get("/api/zip")
def make_zip(ids: str):
    picked = [d for d in (library.get(i) for i in ids.split(",")) if d]
    return _attachment(library.make_zip(picked), f"HESCO_documents_{dt.date.today():%d-%m-%Y}.zip")


def _attachment(blob: bytes, name: str):
    return Response(blob, media_type="application/zip",
                    headers={"Content-Disposition": f'attachment; filename="{name}"'})


@app.post("/api/open-file")
async def open_file(file: UploadFile = File()):
    try:
        raw = json.loads(await file.read())
        kind = library.guess_kind(raw) or bad("There is no document in this file.")
    except ValueError:
        bad("This is not a data file of this program.")
    d = library.get((raw.get("_doc") or {}).get("id", ""))
    return _opened(kind, raw, d)


# ---------------------------------------------------------------- drafts
@app.put("/api/drafts/{key}")
def put_draft(key: str, kind: str = Body(), data: dict = Body(), doc_id: str = Body("")):
    if not re.fullmatch(r"[a-z0-9-]{6,40}", key):
        bad("Bad key.")
    library.save_draft(key, kind, _model(kind, data).model_dump(), doc_id)
    return {"ok": True}


@app.get("/api/drafts/{key}")
def get_draft(key: str):
    d = next((d for d in library.list_drafts() if d["key"] == key), None) or bad("This draft is gone.", 404)
    return _opened(d["kind"], d["data"], library.get(d.get("doc_id") or ""))


@app.delete("/api/drafts/{key}")
def drop_draft(key: str):
    library.drop_draft(key)
    return {"ok": True}


# ================================================================== register
@app.get("/api/register")
def register(fy: str = ""):
    book, entries = powers.load_book(), powers.load_register()
    now = powers.fiscal_year()
    years = sorted({powers.fy_of(e) for e in entries} - {""} | {now}, reverse=True)
    fy = fy if fy in years else now
    shown = sorted((e for e in entries if (powers.fy_of(e) or now) == fy), key=lambda e: e.get("created", ""),
                   reverse=True)
    titles = {a.id: a.title for a in book.authorities}
    by_reg = {d.data["register_id"]: d.id for d in reversed(library.list_docs("noting")) if d.data["register_id"]}
    clauses = []
    for c in book.clauses:
        mine = [(bool(e.get("approved")), a) for e in shown for x, a in powers.parts_of(e) if x == c.clause]
        if mine or c.yearly_budget is not None:
            clauses.append({"clause": c.clause, "nature": c.nature, "approved": sum(a for ok, a in mine if ok),
                            "pending": sum(a for ok, a in mine if not ok), "budget": c.yearly_budget})
    return {"years": years, "fy": fy, "clauses": clauses, "entries": [
        {"id": e["id"], "approved": bool(e.get("approved")), "on": str(powers.iso_date(e.get("approved_on")) or ""),
         "subject": e.get("subject", ""), "voucher_text": wording.nice_case(e.get("subject", "")),
         "amount": e.get("amount", 0), "clause": ", ".join(c for c, _ in powers.parts_of(e)),
         "authority": titles.get(e.get("authority"), ""), "created": e.get("created", "")[:10],
         "doc": by_reg.get(e["id"], "")} for e in shown]}


@app.post("/api/register/{entry}")
def register_change(entry: str, approved: bool = Body(), on: str = Body("")):
    with files_lock:
        powers.set_approved(entry, approved, powers.iso_date(on))
    return {"ok": True}


@app.delete("/api/register/{entry}")
def register_remove(entry: str):
    with files_lock:
        powers.delete_entry(entry)
    return {"ok": True}


@app.get("/api/people")
def people():
    """Labourers paid before, and labour receipts that can go into a voucher."""
    seen, receipts = {}, []
    for d in library.list_docs("labour"):
        key = (d.data["receiver_name"].strip().lower(), d.data["father_name"].strip().lower())
        if key[0]:
            seen.setdefault(key, {k: d.data[k] for k in ("receiver_name", "father_name", "cnic")})
        day = wording._date(d.data["date"])
        receipts.append({"id": d.id, "name": d.data["receiver_name"], "amount": d.amount,
                         "date": day.strftime("%d.%m.%y") if day else "", "work": d.data["work_text"]})
    return {"people": list(seen.values()), "receipts": receipts}


# ================================================================== settings
@app.post("/api/settings")
def settings(changes: dict = Body(embed=True)):
    config.put(changes)
    return _config()


@app.get("/api/models/{which}")
def models(which: str):
    return llm.list_models("openai" if which == "openai" else "gemini")


@app.get("/api/backup")
def backup():
    """Documents, versions and register. Keys and drafts are left out."""
    skip = {"settings.json", "_session_secret"}
    buf = io.BytesIO()
    with files_lock, zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for p in OUT.rglob("*"):
            if p.is_file() and p.name not in skip and "_drafts" not in p.parts and p.suffix != ".tmp":
                z.write(p, p.relative_to(OUT))
    return _attachment(buf.getvalue(), f"HESCO_backup_{dt.date.today():%d-%m-%Y}.zip")


@app.get("/")
def home():
    return FileResponse(WEB / "index.html")


app.mount("/", StaticFiles(directory=WEB), name="web")

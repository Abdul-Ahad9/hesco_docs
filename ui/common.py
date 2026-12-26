"""Shared pieces of the web app: settings, page state, styling, previews."""
from __future__ import annotations

import datetime as dt
import io
import json
import os
import tempfile
import uuid
from pathlib import Path

import streamlit as st

from hescodocs import DOC_TYPES
from hescodocs import extract as ex
from hescodocs import library as lib
from hescodocs.pdf import docx_to_pdf, find_soffice

ROOT = Path(__file__).resolve().parent.parent
S = st.session_state
SHORT = {"noting": "Noting Sheet", "labour": "Labour Receipt", "voucher": "HESCO Hand Receipt"}
ICON = {"noting": ":material/description:", "labour": ":material/engineering:", "voucher": ":material/receipt_long:"}
DOCX_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"

CSS = """
<style>
.block-container {padding-top: 4.6rem; padding-bottom: 4rem; max-width: 1480px;}
h1 {font-size: 1.75rem !important; font-weight: 650 !important; padding: 0 0 .25rem !important;}
h2 {font-size: 1.25rem !important; font-weight: 620 !important;}
h3 {font-size: 1.05rem !important; font-weight: 620 !important;}
.total-amt {font-size: 1.9rem; font-weight: 680; line-height: 1.15; color: #0F5C7A; font-variant-numeric: tabular-nums;}
.total-words {font-size: .88rem; color: #51636E; margin-top: .15rem;}
.st-key-side_panel {position: sticky; top: 4rem;}
[data-testid="stImage"] img {border: 1px solid #D5DEE4; border-radius: 4px;}
@media (max-width: 900px) {
  .st-key-side_panel {position: static;}
  .block-container {padding-left: 1rem; padding-right: 1rem;}
}
</style>
"""


# ------------------------------------------------------------------ settings
def api_key() -> str:
    return S.get("api_key") or os.environ.get("GEMINI_API_KEY", "").replace("paste-your-key-here", "")


def model_name() -> str:
    return S.get("model_name") or ex.DEFAULT_MODEL


def rs(x) -> str:
    return f"Rs. {x:,.0f}"


def nice_date(iso: str, time: bool = False) -> str:
    try:
        d = dt.datetime.fromisoformat(iso)
    except ValueError:
        return iso
    return d.strftime("%d.%m.%Y, %H:%M" if time else "%d.%m.%Y")


# ------------------------------------------------------------------ the document being edited
# {kind}_data   what is on the screen now (updated on every run)
# {kind}_base   what the fields were filled from. It must stay the same while the user types:
#               feeding edits back into a table editor makes it drop or repeat changes.
# {kind}_ver    part of every field's key; raising it refills the fields from _base
# {kind}_doc    id of the saved document being edited, '' for a new one
# {kind}_saved  fingerprint of the last saved state, to know whether there are unsaved changes
def _copy(data):
    return json.loads(json.dumps(data))


def fingerprint(kind, data) -> str:
    return DOC_TYPES[kind][1].model_validate(data).model_dump_json()


def open_data(kind, data: dict, warnings=(), doc_id="", saved=False):
    """Show this data in the editor. saved=True: nothing to lose yet (just opened, or an empty form)."""
    data = DOC_TYPES[kind][1].model_validate(data).model_dump()    # brings older files up to date
    S.kind = kind
    S[f"{kind}_data"] = data
    S[f"{kind}_warn"] = list(warnings)
    S[f"{kind}_doc"] = doc_id
    S[f"{kind}_saved"] = fingerprint(kind, data) if saved else ""
    S.pop(f"{kind}_preview", None)
    rebase(kind)


def rebase(kind):
    """Refill all fields from the current data."""
    S[f"{kind}_base"] = _copy(S[f"{kind}_data"])
    S[f"{kind}_ver"] = S.get(f"{kind}_ver", 0) + 1


def is_dirty(kind) -> bool:
    data = S.get(f"{kind}_data")
    return bool(data) and fingerprint(kind, data) != S.get(f"{kind}_saved")


def draft_key(kind) -> str:
    if "sid" not in S:
        S.sid = uuid.uuid4().hex[:10]
    return f"{S.sid}-{kind}"


def keep_draft(kind):
    """Unsaved work survives a closed browser or a lost phone connection."""
    if is_dirty(kind):
        now = fingerprint(kind, S[f"{kind}_data"])
        if S.get(f"{kind}_drafted") != now:
            lib.save_draft(draft_key(kind), kind, S[f"{kind}_data"], S.get(f"{kind}_doc", ""))
            S[f"{kind}_drafted"] = now
    elif S.pop(f"{kind}_drafted", None):
        lib.drop_draft(draft_key(kind))


def close(kind):
    for k in ("data", "base", "warn", "doc", "saved", "preview", "drafted", "undo"):
        S.pop(f"{kind}_{k}", None)
    S.pop("sid", None)          # the draft stays; the next document gets a draft of its own


def edit_doc(doc: lib.Doc):
    open_data(doc.kind, doc.data, doc_id=doc.id, saved=True)


def copy_doc(doc: lib.Doc):
    open_data(doc.kind, lib.copy_data(doc))


def resume_draft(d: dict):
    lib.drop_draft(d["key"])
    doc_id = d.get("doc_id", "")
    open_data(d["kind"], d["data"], doc_id=doc_id if doc_id and lib.get(doc_id) else "")


# ------------------------------------------------------------------ previews and downloads
def pdf_images(pdf: Path | bytes, limit: int = 6):
    import pypdfium2 as pdfium
    doc = pdfium.PdfDocument(pdf)
    try:
        return [doc[i].render(scale=1.7).to_pil() for i in range(min(len(doc), limit))]
    finally:
        doc.close()


@st.cache_data(show_spinner="Loading preview…", max_entries=30)
def saved_preview(path: str, mtime: float):
    return pdf_images(Path(path))


def trial_preview(kind, model):
    """Pages of the document as it would print now, without saving it."""
    with tempfile.TemporaryDirectory() as tmp:
        docx = DOC_TYPES[kind][2](model, Path(tmp) / "preview.docx")
        return pdf_images(docx_to_pdf(docx).read_bytes())


def downloads(doc: lib.Doc, key: str):
    """Download buttons of a saved document; missing files can be made again."""
    if doc.pdf:
        # generic type: browsers save the file instead of opening a viewer tab
        st.download_button("Download PDF", doc.pdf.read_bytes(), file_name=doc.pdf.name,
                           mime="application/octet-stream", icon=":material/download:", key=f"pdf{key}",
                           width="stretch", on_click="ignore")
    if doc.docx:
        st.download_button("Download Word (DOCX)", doc.docx.read_bytes(), file_name=doc.docx.name, mime=DOCX_MIME,
                           icon=":material/download:", key=f"docx{key}", width="stretch", on_click="ignore")
    if not doc.pdf or not doc.docx:
        if st.button("Make the missing files", key=f"rebuild{key}", width="stretch",
                     disabled=bool(doc.docx) and not find_soffice(),
                     help="Makes the Word and PDF files again from the saved data."):
            with st.spinner("Making the files…"):
                err = lib.rebuild(doc)
            if err:
                st.error(err)
            else:
                st.rerun()


def to_images(files) -> list:
    """Uploaded files -> [(bytes, mime)] for Gemini. Word files are turned into PDF first."""
    out = []
    for f in files:
        name, blob = f.name.lower(), f.getvalue()
        if name.endswith((".docx", ".doc")):
            with tempfile.TemporaryDirectory() as tmp:
                p = Path(tmp) / ("upload" + Path(name).suffix)
                p.write_bytes(blob)
                out.append((docx_to_pdf(p).read_bytes(), "application/pdf"))
        else:
            ext = Path(name).suffix
            mime = {".pdf": "application/pdf", ".heic": "image/heic", ".heif": "image/heif"}.get(ext)
            out.append((blob, mime or f.type or "image/jpeg"))
    return out


def thumbs(files):
    from PIL import Image
    out = []
    for f in files[:6]:
        if (f.type or "").startswith("image"):
            try:
                im = Image.open(io.BytesIO(f.getvalue()))
                im.thumbnail((400, 400))
                out.append(im)
            except Exception:       # HEIC etc.: Gemini can read it even if the browser can't show it
                pass
    return out

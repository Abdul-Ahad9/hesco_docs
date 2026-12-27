"""The 'Make a document' page: start screen, editor, checks, saving."""
from __future__ import annotations

import json
import re

import pandas as pd
import streamlit as st

from hescodocs import DOC_TYPES, HandReceipt, LabourReceipt, powers, wording
from hescodocs import extract as ex
from hescodocs import library as lib
from hescodocs.models import WORK_UNITS, WORKERS
from hescodocs.money import amount_in_words, fmt, to_number
from hescodocs.pdf import find_soffice

from . import common as c
from .common import S


def page():
    kind = S.setdefault("kind", "noting")
    if S.get("_view") != ("make", kind):       # back from another page: its fields were dropped by Streamlit
        if S.get(f"{kind}_data"):
            c.rebase(kind)
    S["_view"] = ("make", kind)
    if msg := S.pop("_toast", None):
        st.toast(msg)
    if S.get(f"{kind}_data"):
        _editor(kind)
    else:
        _start(kind)


# ================================================================== start screen
def _start(kind):
    st.title("Make a document")
    picked = st.segmented_control("Document type", list(DOC_TYPES), default=kind, key=f"kindpick{kind}",
                                  format_func=lambda k: f"{c.ICON[k]} {c.SHORT[k]}", label_visibility="collapsed")
    if picked and picked != kind:
        S.kind = picked
        st.rerun()

    left, right = st.columns([3, 2], gap="medium")
    with left.container(border=True):
        st.subheader("Read it from a photo")
        files = st.file_uploader(
            "Photos of the handwritten page or bills, or an old document as PDF or Word",
            type=["jpg", "jpeg", "png", "webp", "heic", "heif", "pdf", "docx", "doc"],
            accept_multiple_files=True, key=f"up_{kind}")
        cam = None
        if st.toggle("Use the camera", key=f"camtoggle_{kind}"):
            cam = st.camera_input("Take a photo", key=f"cam_{kind}")
        if pics := c.thumbs(files or []):
            st.image(pics, width=110)
        extra = st.text_input("Instructions for Gemini (optional)", key=f"extra_{kind}",
                              placeholder="e.g. Approving authority is SDO Civil; combine both pages in one noting")
        have = bool(files or cam)
        if st.button("Read with Gemini", type="primary", disabled=not have, icon=":material/document_scanner:"):
            with st.spinner("Reading the pages… this takes 10–40 seconds"):
                try:
                    images = c.to_images(files or []) + ([(cam.getvalue(), "image/jpeg")] if cam else [])
                    data, warnings = ex.extract(kind, images, api_key=c.api_key(), model_name=c.model_name(),
                                                extra_instructions=" ".join([S.get("standing", ""), extra]))
                except Exception as e:
                    st.error(f"Reading failed: {e}")
                else:
                    c.open_data(kind, data.model_dump(), warnings)
                    st.rerun()
        if not c.api_key():
            st.caption("Reading photos needs a Gemini API key. Add it on the Settings page.")

    with right.container(border=True):
        st.subheader("Type it yourself")
        start = "General (blank)"
        if kind == "noting":
            start = st.selectbox("Start from", list(wording.STARTERS),
                                 help="Ready official wording. Fill in the gaps marked […].")
        b1, b2 = st.columns(2)
        if b1.button("Start", type="primary", width="stretch", icon=":material/edit:"):
            c.open_data(kind, _blank(kind, start), saved=True)
            st.rerun()
        if b2.button("See an example", width="stretch"):
            f = {"noting": "noting_29670", "labour": "labour_24810", "voucher": "voucher_103480"}[kind]
            c.open_data(kind, json.loads((c.ROOT / "examples" / f"{f}.json").read_text(encoding="utf-8")), saved=True)
            st.rerun()
        up = st.file_uploader("Open a downloaded data file (.json)", type=["json"], key=f"json_{kind}")
        if up is not None:
            _open_json(up)

    drafts, docs = [d for d in lib.list_drafts() if d["kind"] == kind], lib.list_docs(kind)[:6]
    if drafts:
        st.subheader("Not saved yet")
        for d in drafts[:4]:
            _list_row(d["title"], d["amount"], f"Draft of {c.nice_date(d['at'], True)}", [
                ("Continue", "edit", lambda d=d: c.resume_draft(d)),
                ("Discard", "delete", lambda d=d: lib.drop_draft(d["key"]))], f"dr{d['key']}")
    if docs:
        st.subheader("Recent documents")
        for d in docs:
            _list_row(d.title, d.amount, f"Saved {c.nice_date(d.updated, True)}", [
                ("Edit", "edit", lambda d=d: c.edit_doc(d)),
                ("Copy", "content_copy", lambda d=d: c.copy_doc(d))], f"rc{d.id}")
        if st.button("All saved documents", icon=":material/folder_open:", type="tertiary"):
            st.switch_page(S.pages["library"])


def _list_row(title, amount, sub, buttons, key):
    with st.container(border=True):
        a, b = st.columns([4, 2], vertical_alignment="center")
        a.markdown(f"**{_md(title[:110].strip())}**  \n:gray[{sub} · {c.rs(amount)}]")
        for col, (label, icon, act) in zip(b.columns(len(buttons)), buttons):
            if col.button(label, icon=f":material/{icon}:", key=f"{key}{label}", width="stretch"):
                act()
                st.rerun()


def _md(text) -> str:
    """Show text as it is, without Markdown or math formatting."""
    return re.sub(r"([\\`*_{}\[\]#$~:<>|])", r"\\\1", str(text))


def _open_json(up):
    try:
        raw = json.loads(up.getvalue())
        kind = lib.guess_kind(raw)
        if not kind:
            raise ValueError("no document data in it")
        doc = lib.get((raw.get("_doc") or {}).get("id", ""))
        c.open_data(kind, raw, doc_id=doc.id if doc else "")
    except ValueError as e:
        st.error(f"This file can’t be opened: {str(e)[:200]}")
        return
    st.rerun()


def _blank(kind, start) -> dict:
    if kind == "noting":
        return wording.STARTERS[start]
    if kind == "labour":
        return LabourReceipt(receiver_name="", father_name="", work_text="", rows=[
            {"description": "Labour charges", "labourers": 1, "days": 1, "rate": 0}]).model_dump()
    return HandReceipt(groups=[{"description": "", "entries": []}]).model_dump()


# ================================================================== editor
def _editor(kind):
    model_cls = DOC_TYPES[kind][1]
    data = S[f"{kind}_data"]
    doc = lib.get(S.get(f"{kind}_doc") or "")

    head, btn = st.columns([5, 1], vertical_alignment="center")
    head.title(c.SHORT[kind])
    state = head.empty()
    if btn.button("Close", icon=":material/close:", width="stretch",
                  help="Unsaved changes are kept as a draft on the start screen."):
        if c.is_dirty(kind):
            S["_toast"] = "Kept as a draft"
        c.close(kind)
        st.rerun()

    left, right = st.columns([2, 1], gap="medium")
    with left:
        if warn := S.get(f"{kind}_warn"):
            with st.container(border=True):
                st.markdown(":orange[:material/visibility:] **Gemini was not sure about these. Compare with the photo:**")
                st.markdown("\n".join(f"- {_md(w)}" for w in warn))
                if st.button("I have checked them", key="warn_ok"):
                    S[f"{kind}_warn"] = []
                    st.rerun()
        op = {"noting": _noting_form, "labour": _labour_form, "voucher": _voucher_form}[kind](data)

    S[f"{kind}_data"] = data
    if op:                                  # add / remove / move a card, after all fields have been read
        op()
        c.rebase(kind)
        c.keep_draft(kind)
        st.rerun()
    model = model_cls.model_validate(data)
    c.keep_draft(kind)

    dirty = c.is_dirty(kind)
    if doc:
        state.markdown(f":gray[Editing the document saved on {c.nice_date(doc.updated, True)}]"
                       + (" · :orange[**changes not saved**]" if dirty else " · :green[saved]"))
    else:
        state.markdown(":gray[New document, not saved yet]")

    with right.container(key="side_panel"):
        with st.container(border=True):
            st.html(f"<div class='total-amt'>Rs. {fmt(model.total)}</div>"
                    f"<div class='total-words'>{amount_in_words(model.total)}</div>")
            _actions(kind, model, doc, dirty)
            _checks(kind, model, doc)
        _preview(kind, model, doc, dirty)


def _checks(kind, m, doc):
    if kind == "noting":
        notes = wording.check_noting(m)
        if doc and any(e["id"] == m.register_id and e.get("approved") for e in powers.load_register()):
            notes.insert(0, "This noting is marked as approved in the register. If you change it, "
                            "the register takes over the new amount.")
    elif kind == "labour":
        notes = wording.check_labour(m)
    else:
        approved = {e["id"]: to_number(e.get("amount")) for e in powers.load_register()}
        notes = wording.check_voucher(m, lib.claimed_bills(exclude_id=doc.id if doc else ""), approved)
    if notes:
        with st.expander(f"{len(notes)} thing{'s' if len(notes) > 1 else ''} to check", expanded=True,
                         icon=":material/error:"):
            st.markdown("\n".join(f"- {_md(n)}" for n in notes))
    else:
        st.markdown(":green[:material/check_circle: Nothing missing]")


def _actions(kind, m, doc, dirty):
    def store(existing):
        with st.spinner("Making the Word and PDF files…"):
            new, err = lib.save(kind, m, existing)
        lib.drop_draft(c.draft_key(kind))
        S.pop(f"{kind}_drafted", None)
        c.open_data(kind, new.data, S.get(f"{kind}_warn", []), new.id, saved=True)
        S[f"{kind}_err"] = err
        S["_toast"] = "Saved"
        st.rerun()

    if err := S.pop(f"{kind}_err", None):
        st.error(f"The Word file is saved, but the PDF could not be made: {err}")
    if doc:
        if dirty:
            if st.button("Save changes", type="primary", width="stretch", icon=":material/save:",
                         help="Replaces this document. The earlier version stays available under Saved documents."):
                store(doc)
            if st.button("Save as a new document", width="stretch", icon=":material/library_add:"):
                if kind == "noting":
                    m.register_id = ""
                store(None)
        else:
            c.downloads(doc, f"ed{doc.id}")
    elif st.button("Save and make files", type="primary", width="stretch", icon=":material/save:"):
        store(None)
    if not find_soffice():
        st.caption("LibreOffice is not installed on this computer, so only Word files are made.")


def _preview(kind, m, doc, dirty):
    if doc and not dirty and doc.pdf:
        st.image(c.saved_preview(str(doc.pdf), doc.pdf.stat().st_mtime), width="stretch")
        return
    if not find_soffice():
        return
    now = m.model_dump_json()
    shot = S.get(f"{kind}_preview")
    if st.button("Update preview" if shot else "Preview", width="stretch", icon=":material/preview:",
                 disabled=bool(shot) and shot[0] == now):
        with st.spinner("Making the preview…"):
            try:
                S[f"{kind}_preview"] = (now, c.trial_preview(kind, m))
            except Exception as e:
                st.error(f"The preview could not be made: {e}")
            else:
                st.rerun()
    if shot:
        if shot[0] != now:
            st.caption("The preview is older than your last change.")
        st.image(shot[1], width="stretch")


# ------------------------------------------------------------------ improve wording
def _polish(kind, texts: list, put):
    """Button that improves the wording of `texts`; put(new_texts) writes them back. -> operation or None."""
    op = None
    a, b = st.columns([2, 3], vertical_alignment="center")
    if a.button("Improve wording", icon=":material/auto_fix_high:", key=f"polish_{kind}", width="stretch",
                disabled=not c.api_key() or not any(t.strip() for t in texts),
                help="Gemini corrects grammar and makes the text more formal. Names, figures and amounts "
                     "stay as they are; a rewrite that changes a figure is rejected."):
        with st.spinner("Improving the wording…"):
            try:
                new, notes = ex.polish(texts, c.api_key(), c.model_name(), S.get("standing", ""))
            except Exception as e:
                st.error(f"The wording could not be improved: {e}")
            else:
                def op():
                    S[f"{kind}_undo"] = texts
                    put(new)
                    changed = sum(x != y for x, y in zip(texts, new))
                    S["_toast"] = f"{changed} text{'s' if changed != 1 else ''} improved. Please read them once."
                    if notes:
                        S[f"{kind}_warn"] = notes
    undo = S.get(f"{kind}_undo")
    if undo and len(undo) == len(texts) and undo != texts:
        if b.button("Undo improvement", type="tertiary", icon=":material/undo:", key=f"undo_{kind}"):
            def op():
                put(undo)
                S.pop(f"{kind}_undo", None)
    return op


# ------------------------------------------------------------------ tables
def _table(rows, cols: dict, key: str) -> list:
    """Table editor. cols: name -> column config; number columns are listed in _NUM. Returns the filled rows."""
    df = pd.DataFrame(rows, columns=list(cols))
    for name in cols:
        if name in _NUM:
            df[name] = pd.to_numeric(df[name], errors="coerce").astype("float64")
        else:
            df[name] = df[name].fillna("").astype(str) if len(df) else df[name].astype(object)
    df = st.data_editor(df, num_rows="dynamic", width="stretch", hide_index=True, key=key, column_config=cols, placeholder="")
    out = []
    for r in df.to_dict("records"):
        row = {n: to_number(r[n]) if n in _NUM else
               ("" if r[n] is None or r[n] != r[n] else str(r[n]).strip()) for n in cols}
        if any(v for n, v in row.items() if n not in ("clause", "unit", "cm_no")):
            out.append(row)
    return out


_NUM = {"quantity", "rate", "amount", "labourers", "days"}


def _cards(kind, groups, noun, title_key, title_label, rows_key, cols, foot=None):
    """One card per group (approval / section), each with its own table. Returns (groups, operation or None)."""
    ver, out, op = S[f"{kind}_ver"], [], None
    many = len(groups) > 1

    def change(fn):
        def run():
            now = S[f"{kind}_data"]["groups" if kind == "voucher" else "sections"]
            fn(now)
        return run

    for i, g in enumerate(groups):
        with st.container(border=True):
            a, b = st.columns([6, 2], vertical_alignment="bottom")
            title = a.text_area(f"{noun} {i + 1}: {title_label}", g[title_key], key=f"gt{kind}{ver}_{i}", height=68)
            with b.container(horizontal=True, horizontal_alignment="right", gap="small"):
                if i and st.button("", icon=":material/arrow_upward:", key=f"up{kind}{ver}_{i}", help="Move up"):
                    op = change(lambda now, i=i: now.insert(i - 1, now.pop(i)))
                if many and st.button("", icon=":material/delete:", key=f"rm{kind}{ver}_{i}",
                                      help=f"Remove this {noun.lower()} and its rows"):
                    op = change(lambda now, i=i: now.pop(i))
            rows = _table(g[rows_key], cols, f"tb{kind}{ver}_{i}")
            new = {**g, title_key: title.strip(), rows_key: rows}
            out.append(new)
            if foot:
                op = foot(i, new, change) or op
    return out, op, change


# ------------------------------------------------------------------ noting
def _paras(txt):
    return [p.strip() for p in re.split(r"\n\s*\n", txt or "") if p.strip()]


def _noting_form(data):
    base, k = S.noting_base, f"noting{S.noting_ver}"
    book = powers.load_book()
    st.subheader("Subject and background")
    data["subject"] = st.text_area("Subject", base["subject"], height=80, key=f"subj{k}")
    data["paragraphs_before"] = _paras(st.text_area(
        "Paragraphs before the estimate", "\n\n".join(base["paragraphs_before"]), height=220, key=f"pb{k}",
        help="Leave a blank line between paragraphs. They are numbered automatically. **text** prints bold."))

    st.subheader("Estimate")
    lump = st.toggle("One lump-sum amount, no list of items", key=f"islump{k}",
                     value=not any(s["items"] for s in base["sections"]) and base["lump_sum"] > 0)
    op = None
    if lump:
        data["sections"] = []
        data["lump_sum"] = st.number_input("Amount (Rs.)", value=float(base["lump_sum"] or 0), min_value=0.0,
                                           step=100.0, format="%.0f", key=f"lump{k}")
    else:
        data["lump_sum"] = 0
        data["table_intro"] = st.text_input("Line above the table", base.get("table_intro") or
                                            "The estimated expenditure is as under:", key=f"ti{k}")
        clauses = [""] + [x.clause for x in book.clauses]
        cc = st.column_config
        cols = {"description": cc.TextColumn("Item", width=235),
                "quantity": cc.NumberColumn("Qty", min_value=0, format="%g", width=60),
                "unit": cc.TextColumn("Unit", width=65),
                "rate": cc.NumberColumn("Rate (Rs.)", min_value=0, format="localized", width=95),
                "clause": cc.SelectboxColumn("Clause", options=clauses, width=75,
                                             help="Only when the noting cites several clauses: the one this item "
                                                  "falls under, e.g. 6.2 for purchases, 10.20 for labour.")}

        def foot(i, s, change):
            total = sum(r["quantity"] * r["rate"] for r in s["items"])
            st.caption(f"{len(s['items'])} items · section total Rs. {fmt(total)}")

        groups = base["sections"] or [{"title": "", "items": []}]
        data["sections"], op, change = _cards("noting", groups, "Section", "title",
                                              "heading (may stay empty if there is only one)", "items", cols, foot=foot)
        if st.button("Add a section", icon=":material/add:", key=f"addsec{k}",
                     help="For another building, flat or part of the work. Sections are lettered A, B, C…"):
            op = change(lambda now: now.append({"title": "", "items": []}))

    st.subheader("Financial power and request")
    _powers_box(data, base, book, k)
    data["paragraphs_after"] = _paras(st.text_area(
        "Paragraphs after the estimate", "\n\n".join(base["paragraphs_after"]), height=300, key=f"pa{k}"))
    with st.popover("What the words in { } mean", type="tertiary"):
        st.markdown("They are filled in when the document is made, so they always match the total and the clause:\n"
                    "- `{AMOUNT}`: Rs. 16,500/- (Rupees Sixteen Thousand Five Hundred Only)\n"
                    "- `{AMOUNT_SHORT}`: Rs. 16,500/- only\n"
                    "- `{CLAUSE}`, `{NATURE}`: number and wording of the clause\n"
                    "- `{AUTHORITY}`: the approving authority")

    nb = len(data["paragraphs_before"])

    def put(new):
        data["subject"], data["paragraphs_before"], data["paragraphs_after"] = new[0], new[1:nb + 1], new[nb + 1:]
    return _polish("noting", [data["subject"], *data["paragraphs_before"], *data["paragraphs_after"]], put) or op


def _powers_box(data, base, book, k):
    opts = [x.clause for x in book.clauses]
    opts += [x for x in base.get("clauses") or [] if x not in opts]
    a, b = st.columns(2)
    data["clauses"] = a.multiselect(
        "Clause(s)", opts, default=base.get("clauses") or [], key=f"cl{k}", placeholder="Choose a clause",
        help="Usually one. Choose more when the work falls under several, e.g. purchase of items (6.2) together "
             "with labour (10.20), or administrative approval and technical sanction.",
        format_func=lambda x: f"{x} · {book.get(x).nature}" if book.get(x) else f"{x} (not in the book)")
    doc = DOC_TYPES["noting"][1].model_validate(data)
    parts, rid = doc.clause_parts(), data.get("register_id", "")
    auto = book.competent_all(parts, rid)
    auth_opts = [""] + [x.id for x in book.authorities]
    single = book.get(parts[0][0]) if len(parts) == 1 else None
    chosen = base.get("authority") if base.get("authority") in auth_opts else ""
    data["authority"] = b.selectbox(
        "Approving authority", auth_opts, index=auth_opts.index(chosen), key=f"au{k}",
        format_func=lambda x: (f"Automatic: {auto.title if auto else '____'}" if not x else
                               book.auth(x).title + (f" (up to {single.limit_text(x)})" if single else "")))
    au = data["authority"]

    for x in doc.clause_list:
        if x not in data["clauses"]:
            st.info(f"Clause {x} is set on some items, so the noting cites it too.")
    for x in data["clauses"]:
        if x not in dict(parts):
            st.warning(f"No item falls under clause {x}, so it is left out of the noting.")
    unknown = [x for x, _ in parts if not book.get(x)]
    if not parts:
        st.warning("Choose the clause. Until then the clause and the authority print as ____.")
        return
    if unknown:
        st.warning(f"Clause {', '.join(unknown)} is not in financial_powers.json, so the authority can’t be worked out.")
        return
    if len(parts) > 1:
        st.dataframe(pd.DataFrame([{
            "Clause": x, "Nature": book.get(x).nature, "Amount (Rs.)": fmt(amt),
            "Lowest competent": getattr(book.competent(x, amt, rid), "title", "none")} for x, amt in parts]),
            width="stretch", hide_index=True)
        untagged = [i for i in doc.items if not i.clause]
        if untagged and len({amt for _, amt in parts}) > 1:
            st.caption(f"{len(untagged)} item(s) without a clause count under every clause.")
    for x, amt in parts:
        clause = book.get(x)
        for who in book.authorities:         # per-case limit is enough, but the yearly limit is used up
            left, lim = powers.yearly_left(clause, who.id, rid), clause.limits.get(who.id)
            if left is not None and lim is not None and left < amt <= lim:
                st.warning(f"{who.title}: only {c.rs(max(left, 0))} is left of the yearly limit of "
                           f"{c.rs(clause.yearly_limits[who.id])} under clause {x} (FY {powers.fiscal_year()}).")
    if au:
        bad = [(x, amt) for x, amt in parts if not book.can_approve(x, au, amt, rid)]
        for x, amt in bad:
            st.error(f"{book.auth(au).title} cannot approve Rs. {fmt(amt)} under clause {x} "
                     f"(limit: {book.get(x).limit_text(au)}).")
        if not bad and auto and auto.id != au:
            st.info(f"{auto.title}, a lower authority, could already approve this noting.")
    elif auto:
        st.success(f"{auto.title} is the lowest authority competent for Rs. {fmt(doc.total)} under "
                   + (f"clause {parts[0][0]}." if len(parts) == 1 else "every clause cited."))
    else:
        for x, amt in parts:
            if book.competent(x, amt, rid) is None:
                clause = book.get(x)
                st.error(f"None of the listed authorities can approve Rs. {fmt(amt)} under clause {x}. Limits: "
                         + ", ".join(f"{w.title} {clause.limit_text(w.id)}" for w in book.authorities
                                     if w.id in clause.limits))
    for x, amt in parts:
        clause = book.get(x)
        if clause.note:
            st.caption(f"Note in the book, clause {x}: {_md(clause.note)}")
        if clause.yearly_budget is not None:
            used = powers.used_budget(x, exclude_id=rid)
            left = clause.yearly_budget - used
            st.progress(min(used / clause.yearly_budget, 1.0) if clause.yearly_budget else 1.0,
                        text=f"Clause {x}, FY {powers.fiscal_year()}: {c.rs(used)} approved of "
                             f"{c.rs(clause.yearly_budget)}, {c.rs(left)} left")
            if amt > left:
                st.error(f"Rs. {fmt(amt)} is more than the {c.rs(left)} left in the yearly budget of clause {x}.")


# ------------------------------------------------------------------ labour receipt
def _date_field(col, label, value, key):
    """Date picker; dates typed in another form stay editable as text."""
    d = wording._date(value)
    if value.strip() and d is None:
        return col.text_input(label, value, key=key + "t")
    d = col.date_input(label, d, format="DD.MM.YYYY", key=key, help="Leave empty for a blank to fill in by hand.")
    return d.strftime("%d.%m.%Y") if d else ""


def _labour_form(data):
    base, k = S.labour_base, f"labour{S.labour_ver}"
    op = None
    st.subheader("Receiver")
    known = {}
    for d in lib.list_docs("labour"):
        known.setdefault((d.data["receiver_name"].strip().lower(), d.data["father_name"].strip().lower()), d.data)
    if known:
        pick = st.selectbox("Paid before", list(known.values()), index=None, key=f"kn{k}",
                            placeholder="Choose someone to fill in name and CNIC",
                            format_func=lambda d: f"{d['receiver_name']} S/o {d['father_name']}")
        if pick:
            def op():
                for f in ("receiver_name", "father_name", "cnic"):
                    data[f] = pick[f]
    a, b = st.columns(2)
    data["receiver_name"] = a.text_input("Name", base["receiver_name"], key=f"rn{k}").strip()
    data["father_name"] = b.text_input("Father’s name", base["father_name"], key=f"fn{k}").strip()
    a, b = st.columns(2)
    data["cnic"] = wording.clean_cnic(a.text_input("CNIC", base["cnic"], key=f"cn{k}", placeholder="41301-1234567-1",
                                                   help="Leave empty for a blank to fill in by hand."))
    data["date"] = _date_field(b, "Date", base["date"], f"dt{k}")

    st.subheader("Work and payment")
    data["work_text"] = st.text_area(
        "Labour charges for …", base["work_text"], height=80, key=f"wt{k}",
        placeholder="carrying out excavation and refilling work at 132 KV Colony, Qasimabad")
    cc = st.column_config
    units = [*WORKERS, *WORK_UNITS]
    units += sorted({r["unit"] for r in base["rows"]} - set(units) - {""})
    rows = _table(base["rows"], {
        "description": cc.TextColumn("Description of work", width=145),
        "period": cc.TextColumn("Dates", width=85,
                                help="Optional, e.g. 27.10.26 to 28.10.26. The column is printed only if you use it."),
        "labourers": cc.NumberColumn("No.", min_value=0, format="%g", width=62),
        "unit": cc.SelectboxColumn("Of", options=units, width=85, default="Labourer"),
        "days": cc.NumberColumn("Days", min_value=0, format="%g", width=65,
                                help="Leave empty for work paid by the job, trip or Rft."),
        "rate": cc.NumberColumn("Rate (Rs.)", min_value=0, format="localized", width=95,
                                help="Per person per day, or per job / trip / Rft."),
    }, f"rows{k}")
    data["rows"] = [{**r, "description": r["description"] or "Labour charges", "unit": r["unit"] or "Labourer"}
                    for r in rows]
    m = LabourReceipt.model_validate(data)
    if m.rows:
        st.caption("  \n".join(f"{_md(r.description)}: {r.quantity_text} at {fmt(r.rate)} = Rs. {fmt(r.amount)}"
                               for r in m.rows))
    names = {"auto": "When needed", "yes": "Always", "no": "Never"}
    t = st.segmented_control("Payment table in the receipt", list(names), default=base.get("table") or "auto",
                             format_func=names.get, key=f"tbl{k}",
                             help="“When needed” prints the table unless the payment is a single lump sum.")
    data["table"] = t or "auto"
    st.caption("The receipt will show the payment table." if LabourReceipt.model_validate(data).has_table else
               "The receipt will state the amount in the text only, without a table.")

    st.subheader("Payer")
    data["payer_text"] = st.text_input("Received from", base["payer_text"], key=f"pt{k}")
    data["payer_signature_name"] = st.text_input("Name under the payer’s signature", base["payer_signature_name"],
                                                 key=f"ps{k}")

    def put(new):
        data["work_text"] = new[0]
    return _polish("labour", [data["work_text"]], put) or op


# ------------------------------------------------------------------ voucher
def _voucher_form(data):
    base, k = S.voucher_base, f"voucher{S.voucher_ver}"
    st.subheader("Approvals and bills")
    st.caption("One card for each approval. List every vendor (M/s) paid under it as a row of the same card.")
    cc = st.column_config
    cols = {"date": cc.TextColumn("Date", width=80, help="dd.mm.yy"),
            "cm_no": cc.TextColumn("CM#", width=70, help="Cash memo or bill number"),
            "firm": cc.TextColumn("Vendor (M/s)", width=255),
            "amount": cc.NumberColumn("Amount (Rs.)", min_value=0, format="localized", width=110)}
    receipts = lib.list_docs("labour")

    def foot(i, g, change):
        op = None
        a, b = st.columns([3, 2], vertical_alignment="center")
        n = len(g["entries"])
        a.caption(f"{n} bill{'s' if n != 1 else ''} · Rs. {fmt(sum(e['amount'] for e in g['entries']))}")
        if receipts:
            with b.popover("Add a labour receipt", icon=":material/engineering:", width="stretch"):
                d = st.selectbox("Saved labour receipt", receipts, index=None, key=f"lr{k}_{i}",
                                 format_func=lambda d: f"{d.data['receiver_name']}, {c.rs(d.amount)}, "
                                                       f"{d.data['date'] or c.nice_date(d.created)}")
                if st.button("Add", key=f"lradd{k}_{i}", type="primary", disabled=d is None):
                    day = wording._date(d.data["date"])
                    op = change(lambda now: now[i]["entries"].append({
                        "date": day.strftime("%d.%m.%y") if day else "", "cm_no": "-", "amount": d.amount,
                        "firm": f"Payment Hand Receipt of Hiring Labour ({d.data['receiver_name']}) "
                                "*(N.I.C. copy attached)*"}))
        return op

    groups = base["groups"] or [{"description": "", "entries": [], "register_id": ""}]
    data["groups"], op, change = _cards("voucher", groups, "Approval", "description", "what was approved", "entries",
                                        cols, foot=foot)
    for g in data["groups"]:
        for e in g["entries"]:
            e["cm_no"] = e["cm_no"] or "-"
    a, b = st.columns(2)
    if a.button("Add another approval", icon=":material/add:", key=f"addg{k}", width="stretch"):
        op = change(lambda now: now.append({"description": "", "entries": [], "register_id": ""}))
    used = {g.get("register_id") for g in data["groups"]}
    reg = [e for e in sorted(powers.load_register(), key=lambda e: e.get("created", ""), reverse=True)
           if e["id"] not in used]
    if reg:
        with b.popover("Add from the approvals register", icon=":material/fact_check:", width="stretch"):
            picks = st.multiselect("Notings", reg, key=f"reg{k}",
                                   format_func=lambda e: f"{wording.nice_case(e.get('subject', ''))[:80]} "
                                                         f"({c.rs(to_number(e.get('amount')))}"
                                                         f"{', approved' if e.get('approved') else ''})")
            if st.button("Add", key=f"regadd{k}", type="primary", disabled=not picks):
                def add(now):
                    now[:] = [g for g in now if g["description"] or g["entries"]]
                    now.extend({"description": wording.nice_case(e["subject"]), "entries": [],
                                "register_id": e["id"]} for e in picks)
                op = change(add)
    data["subtotals"] = st.toggle("Print a sub-total under each approval", base.get("subtotals", False), key=f"st{k}")

    st.subheader("Voucher details")
    a, b = st.columns(2)
    data["voucher_no"] = a.text_input("Voucher No.", base["voucher_no"], key=f"vn{k}",
                                      help="Leave empty for a blank to fill in by hand.")
    data["dated"] = _date_field(b, "Dated", base["dated"], f"vd{k}")
    data["purpose"] = st.text_area("Purpose of the payment", base["purpose"], height=80, key=f"pp{k}")
    with st.expander("Office, payee and signature"):
        a, b = st.columns(2)
        data["division"] = a.text_input("Division", base["division"], key=f"dv{k}")
        data["sub_division"] = b.text_input("Sub-Division", base["sub_division"], key=f"sd{k}")
        data["pay_by_me"] = st.text_input("Pay by me", base["pay_by_me"], key=f"pm{k}")
        data["paid_through"] = st.text_input("Received payment through", base["paid_through"], key=f"pth{k}")
        data["signatory"] = st.text_input("Signatory", base["signatory"], key=f"sg{k}")

    def put(new):
        data["purpose"] = new[0]
        for g, t in zip(data["groups"], new[1:]):
            g["description"] = t
    return _polish("voucher", [data["purpose"], *(g["description"] for g in data["groups"])], put) or op

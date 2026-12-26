"""Saved documents, approvals register, financial powers and settings."""
from __future__ import annotations

import datetime as dt

import pandas as pd
import streamlit as st

from hescodocs import DOC_TYPES, powers
from hescodocs import extract as ex
from hescodocs import library as lib
from hescodocs.money import to_number
from hescodocs.pdf import find_soffice

from . import common as c
from .common import S


def _go_edit():
    st.switch_page(S.pages["make"])


# ================================================================== saved documents
def library():
    S["_view"] = "library"
    st.title("Saved documents")
    docs = lib.list_docs()
    if not docs:
        st.info("Nothing saved yet. Every document you save is kept here, to download, edit or copy later.")
        _trash()
        return
    a, b, d = st.columns([3, 2, 2])
    q = a.text_input("Search", placeholder="Name, place, shop, item or amount", icon=":material/search:")
    kinds = b.selectbox("Type", ["", *DOC_TYPES], format_func=lambda k: c.SHORT.get(k, "All types"))
    months = sorted({x.created[:7] for x in docs}, reverse=True)
    month = d.selectbox("Month", ["", *months],
                        format_func=lambda m: dt.date.fromisoformat(m + "-01").strftime("%B %Y") if m else "All months")
    words = q.lower().split()
    shown = [x for x in docs if (not kinds or x.kind == kinds) and (not month or x.created.startswith(month))
             and all(w in x.search_text for w in words)]
    if not shown:
        st.info("No document matches. Try fewer words or another month.")
        _trash()
        return
    approved = {e["id"]: bool(e.get("approved")) for e in powers.load_register()}

    def status(x):
        if x.kind != "noting" or x.data.get("register_id") not in approved:
            return ""
        return "Approved" if approved[x.data["register_id"]] else "Pending"

    left, right = st.columns([2, 1], gap="medium")
    with left:
        st.caption(f"{len(shown)} document{'s' if len(shown) != 1 else ''}. Tick one to open it, "
                   "or several to download them together.")
        df = pd.DataFrame([{"Title": x.title, "Type": c.SHORT[x.kind], "Amount": x.amount,
                            "Created": dt.datetime.fromisoformat(x.created), "Status": status(x)} for x in shown])
        sel = st.dataframe(df, width="stretch", hide_index=True, on_select="rerun", selection_mode="multi-row",
                           height=min(38 + 35 * len(shown), 640),
                           key=f"lib{hash((q, kinds, month, tuple(x.id + x.updated for x in shown)))}",
                           column_config={"Title": st.column_config.TextColumn(width=235),
                                          "Type": st.column_config.TextColumn(width=125),
                                          "Amount": st.column_config.NumberColumn("Amount (Rs.)", format="localized"),
                                          "Created": st.column_config.DatetimeColumn(format="DD.MM.YYYY")})
        _trash()
    rows = [i for i in sel.selection.rows if i < len(shown)]
    picked = [shown[i] for i in rows]
    with right.container(key="side_panel"):
        if not picked:
            st.info("Tick a document in the list to download, edit or copy it.")
        elif len(picked) > 1:
            with st.container(border=True):
                st.subheader(f"{len(picked)} documents")
                st.html(f"<div class='total-amt'>{c.rs(sum(x.amount for x in picked))}</div>")
                st.download_button("Download all (ZIP)", lib.make_zip(picked), type="primary", width="stretch",
                                   file_name=f"HESCO_documents_{dt.date.today():%d-%m-%Y}.zip",
                                   mime="application/zip", icon=":material/folder_zip:", on_click="ignore")
        else:
            _details(picked[0])


def _details(x: lib.Doc):
    with st.container(border=True):
        st.html(f"<div class='total-amt'>{c.rs(x.amount)}</div>"
                f"<div class='total-words'>{c.SHORT[x.kind]} · created {c.nice_date(x.created)}"
                + (f" · changed {c.nice_date(x.updated, True)}" if x.updated != x.created else "") + "</div>")
        a, b = st.columns(2)
        if a.button("Edit", type="primary", icon=":material/edit:", width="stretch"):
            c.edit_doc(x)
            _go_edit()
        if b.button("Make a copy", icon=":material/content_copy:", width="stretch",
                    help="Starts a new document with the same content. The old one stays as it is."):
            c.copy_doc(x)
            _go_edit()
        c.downloads(x, x.id)
        with st.expander("Data file and earlier versions"):
            st.download_button("Download data (.json)", x.path.read_bytes(), file_name=x.path.name,
                               mime="application/json", width="stretch", on_click="ignore")
            for v in lib.versions(x):
                if st.button(f"Open the version of {c.nice_date(v.updated, True)} ({c.rs(v.amount)})",
                             key=f"v{v.path.name}", width="stretch",
                             help="Opens it in the editor. Nothing changes until you save."):
                    c.open_data(x.kind, v.data, doc_id=x.id)
                    _go_edit()
        if st.button("Delete", icon=":material/delete:", type="tertiary"):
            _confirm_delete(x)
    if x.pdf:
        st.image(c.saved_preview(str(x.pdf), x.pdf.stat().st_mtime), width="stretch")


@st.dialog("Delete this document?")
def _confirm_delete(x: lib.Doc):
    st.write("It moves to “Deleted documents” at the bottom of the list and can be restored from there.")
    if x.kind == "noting":
        st.write("Its line in the approvals register stays. Remove that on the register page if needed.")
    if st.button("Delete", type="primary", width="stretch"):
        lib.delete(x)
        st.rerun()


def _trash():
    gone = lib.list_trash()
    if not gone:
        return
    with st.expander(f"Deleted documents ({len(gone)})"):
        for x in gone:
            a, b = st.columns([4, 1], vertical_alignment="center")
            a.text(f"{x.title[:90]} ({c.rs(x.amount)})")
            if b.button("Restore", key=f"rs{x.path.parent.name}", width="stretch"):
                lib.restore(x)
                st.rerun()


# ================================================================== approvals register
def register():
    S["_view"] = "register"
    book = powers.load_book()
    st.title("Approvals register")
    st.caption("Every saved noting is listed here. Tick Approved once it is signed. Only approved notings count "
               "against the yearly limits (financial year 1 July to 30 June).")
    entries = powers.load_register()
    fys = sorted({powers.fy_of(e) for e in entries} - {""} | {powers.fiscal_year()}, reverse=True)
    fy = st.selectbox("Financial year", fys, width=220)
    shown = [e for e in entries if (powers.fy_of(e) or powers.fiscal_year()) == fy]
    if not shown:
        st.info("No notings in this financial year yet.")
        return
    done = [e for e in shown if e.get("approved")]
    wait = [e for e in shown if not e.get("approved")]
    a, b = st.columns(2)

    def count(x):
        return f"{len(x)} noting{'s' if len(x) != 1 else ''}"
    a.metric("Approved", c.rs(sum(to_number(e.get("amount")) for e in done)), count(done),
             delta_color="off", delta_arrow="off", border=True)
    b.metric("Waiting for approval", c.rs(sum(to_number(e.get("amount")) for e in wait)), count(wait),
             delta_color="off", delta_arrow="off", border=True)

    st.subheader("Notings")
    titles = {x.id: x.title for x in book.authorities}
    df = pd.DataFrame([{
        "id": e["id"], "Approved": bool(e.get("approved")), "Approved on": powers.iso_date(e.get("approved_on")),
        "Subject": e.get("subject", ""), "Amount": to_number(e.get("amount")),
        "Clause": ", ".join(x for x, _ in powers.parts_of(e)),
        "Authority": titles.get(e.get("authority"), e.get("authority", "")),
        "Created": e.get("created", "")[:10], "Remove": False}
        for e in sorted(shown, key=lambda e: e.get("created", ""), reverse=True)])
    df["Approved on"] = pd.to_datetime(df["Approved on"])
    df["Created"] = pd.to_datetime(df["Created"], errors="coerce")
    ver = S.setdefault("reg_ver", 0)
    edited = st.data_editor(
        df, width="stretch", hide_index=True, key=f"register{fy}{ver}", placeholder="",
        disabled=["id", "Created", "Clause", "Authority", "Amount", "Subject"],
        column_config={"id": None, "Approved on": st.column_config.DateColumn(format="DD.MM.YYYY"),
                       "Created": st.column_config.DateColumn(format="DD.MM.YYYY"),
                       "Amount": st.column_config.NumberColumn("Amount (Rs.)", format="localized"),
                       "Subject": st.column_config.TextColumn(width=380),
                       "Remove": st.column_config.CheckboxColumn(help="Take a noting that was a mistake off the "
                                                                      "register. The document itself stays.")})
    changed = not edited.equals(df)
    if st.button("Save changes", type="primary", disabled=not changed, icon=":material/save:"):
        old = {r["id"]: r for r in df.to_dict("records")}
        for r in edited.to_dict("records"):
            was = old[r["id"]]
            on = None if pd.isna(r["Approved on"]) else pd.Timestamp(r["Approved on"]).date()
            if r["Remove"]:
                powers.delete_entry(r["id"])
            elif r["Approved"] != was["Approved"] or r["Approved on"] is not was["Approved on"]:
                # a date typed in without the tick also means: approved
                ok = bool(r["Approved"]) or (on is not None and not was["Approved"])
                powers.set_approved(r["id"], ok, on)
        S.reg_ver += 1
        S["_reg_ok"] = True
        st.rerun()
    if S.pop("_reg_ok", None):
        st.toast("Register saved")

    summary = []
    for cl in book.clauses:
        mine = [(e, amt) for e in shown for x, amt in powers.parts_of(e) if x == cl.clause]
        if not mine and cl.yearly_budget is None:
            continue
        used = sum(amt for e, amt in mine if e.get("approved"))
        summary.append({"Clause": cl.clause, "Nature": cl.nature, "Approved": used,
                        "Pending": sum(amt for e, amt in mine if not e.get("approved")),
                        "Yearly budget": "No limit" if cl.yearly_budget is None else f"{cl.yearly_budget:,.0f}",
                        "Left": "" if cl.yearly_budget is None else f"{cl.yearly_budget - used:,.0f}"})
    st.subheader("By clause")
    num = st.column_config.NumberColumn(format="localized")
    st.dataframe(pd.DataFrame(summary), width="stretch", hide_index=True,
                 column_config={x: num for x in ("Approved", "Pending")})
    st.caption("Yearly budgets come from financial_powers.json.")


# ================================================================== financial powers
def powers_page():
    S["_view"] = "powers"
    book = powers.load_book()
    st.title("Book of Financial Powers")
    st.caption(f"Limits for one case, in rupees. A dash means no power under that clause. "
               f"To change them, edit {powers.POWERS_FILE.name}.")
    a, b = st.columns([3, 2])
    q = a.text_input("Search", placeholder="Clause number or words, e.g. repair", icon=":material/search:")
    amount = b.number_input("Who can approve this amount? (Rs.)", min_value=0, value=None, step=1000)
    rows = []
    for x in book.clauses:
        if not all(w in f"{x.clause} {x.nature} {x.note}".lower() for w in q.lower().split()):
            continue
        row = {"Clause": x.clause, "Nature": x.nature}
        if amount:
            row["Lowest competent"] = getattr(book.competent(x.clause, amount), "title", "none")
        row.update({w.title: x.limit_text(w.id) for w in book.authorities})
        row["Yearly budget"] = "No limit" if x.yearly_budget is None else c.rs(x.yearly_budget)
        row["Note"] = x.note
        rows.append(row)
    if rows:
        st.dataframe(pd.DataFrame(rows), width="stretch", hide_index=True, height=620)
    else:
        st.info("No clause matches these words.")
    st.caption("Authorities, lowest first: " + " → ".join(f"{x.title} ({x.book_level})" for x in book.authorities))


# ================================================================== settings
def settings():
    S["_view"] = "settings"
    st.title("Settings")
    a, _ = st.columns([3, 2])
    with a.container(border=True):
        st.subheader("Gemini")
        if c.api_key() and not S.get("api_key"):
            st.markdown(":green[:material/check_circle: API key loaded from .env]")
        else:
            S.api_key = st.text_input("API key", S.get("api_key", ""), type="password",
                                      help="Free key: aistudio.google.com/apikey. It is kept for this session only; "
                                           "put GEMINI_API_KEY=… in .env to keep it.").strip()
        S.model_name = st.text_input("Model", c.model_name(),
                                     help="gemini-flash-latest is always Google’s current Flash model.").strip()
        if st.button("Show available models", disabled=not c.api_key()):
            try:
                st.write(ex.list_models(c.api_key()))
            except Exception as e:
                st.error(f"The models could not be listed: {e}")
        S.standing = st.text_area("Instructions for every document (optional)", S.get("standing", ""),
                                  placeholder="e.g. Always write Power Wing Colony in full", height=80)
    with a.container(border=True):
        st.subheader("Files")
        st.markdown(":green[:material/check_circle: LibreOffice found, PDF files are made]" if find_soffice() else
                    ":orange[:material/warning: LibreOffice not found: only Word files are made]")
        docs = lib.list_docs()
        st.write(f"{len(docs)} saved documents in `{lib.OUT}`")
        if docs and st.button("Prepare a backup of everything"):
            st.download_button("Download backup (ZIP)", _backup(), mime="application/zip", type="primary",
                               file_name=f"HESCO_backup_{dt.date.today():%d-%m-%Y}.zip", on_click="ignore")


def _backup() -> bytes:
    """The whole output folder: documents, versions and the register."""
    import io
    import zipfile
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for p in lib.OUT.rglob("*"):
            if p.is_file() and "_drafts" not in p.parts:
                z.write(p, p.relative_to(lib.OUT))
    return buf.getvalue()

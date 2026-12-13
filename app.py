"""HESCO Document Maker: photo -> review -> DOCX + PDF.

Run:  streamlit run app.py
"""
from __future__ import annotations

import datetime as dt
import hmac
import json
import os
import re
from pathlib import Path

import pandas as pd
import streamlit as st

ROOT = Path(__file__).resolve().parent


# ------------------------------------------------------------------ settings
def load_env():
    env = ROOT / ".env"
    if env.exists():
        for line in env.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


load_env()

from hescodocs import DOC_TYPES, HandReceipt, LabourReceipt, Noting  # noqa: E402
from hescodocs import extract as ex  # noqa: E402
from hescodocs import powers  # noqa: E402
from hescodocs.money import amount_in_words, fmt, to_number  # noqa: E402
from hescodocs.pdf import docx_to_pdf, find_soffice  # noqa: E402

OUT = ROOT / "output"
OUT.mkdir(exist_ok=True)

st.set_page_config(page_title="HESCO Document Maker", page_icon="📄", layout="wide")


# ------------------------------------------------------------------ password (for the VPS)
def check_password() -> bool:
    pw = os.environ.get("APP_PASSWORD", "")
    if not pw or st.session_state.get("authed"):
        return True
    st.title("HESCO Document Maker")
    entered = st.text_input("Password", type="password")
    if entered and hmac.compare_digest(entered, pw):
        st.session_state.authed = True
        st.rerun()
    elif entered:
        st.error("Wrong password")
    return False


if not check_password():
    st.stop()


# ------------------------------------------------------------------ state helpers
def ver(kind):
    return st.session_state.get(f"{kind}_ver", 0)


def set_data(kind, data: dict, warnings=None):
    data = DOC_TYPES[kind][1].model_validate(data).model_dump()   # brings older saved files up to date
    st.session_state[f"{kind}_data"] = data
    st.session_state[f"{kind}_warn"] = warnings or []
    st.session_state[f"{kind}_ver"] = ver(kind) + 1
    st.session_state.pop(f"{kind}_files", None)


def get_data(kind):
    return st.session_state.get(f"{kind}_data")


def blank(kind) -> dict:
    if kind == "noting":
        return Noting(subject="APPROVAL FOR ", paragraphs_before=[
                          "It is submitted that ",
                          "Accordingly, a physical inspection was carried out and it was observed that ",
                      ], sections=[],
                      paragraphs_after=[
                          "The total cost of the above-mentioned works is estimated at {AMOUNT}.",
                          "As per the **Book of Financial Powers of Distribution Companies**, vide "
                          "**Clause {CLAUSE}**, the **{AUTHORITY}** is competent to accord approval for {NATURE} "
                          "within the delegated financial powers.",
                          "In view of the above, the case is submitted for kind approval of the **{AUTHORITY}** "
                          "for carrying out the above-mentioned works at an estimated cost of {AMOUNT_SHORT}, "
                          "please.",
                          "**Payment against the said expenditure may be claimed through Hand Receipt.**",
                      ]).model_dump()
    if kind == "labour":
        return LabourReceipt(receiver_name="", father_name="", work_text="",
                             rows=[{"description": "Labour charges", "labourers": 1, "days": 1,
                                    "rate": 0}]).model_dump()
    return HandReceipt(groups=[]).model_dump()


def slug(text, n=40):
    s = re.sub(r"[^A-Za-z0-9]+", "_", text or "").strip("_")
    return s[:n].rstrip("_") or "doc"


# ------------------------------------------------------------------ sidebar
with st.sidebar:
    page = st.radio("Page", ["📄 Make documents", "📒 Approvals register", "📚 Financial powers"],
                    label_visibility="collapsed")
    st.divider()
    st.header("Settings")
    has_key = bool(os.environ.get("GEMINI_API_KEY"))
    api_key = os.environ.get("GEMINI_API_KEY", "")
    if not has_key:
        api_key = st.text_input("Gemini API key", type="password",
                                help="Free key from aistudio.google.com/apikey. "
                                     "Put GEMINI_API_KEY=... in .env so you don't have to paste it each time.")
    else:
        st.caption("✅ Gemini API key loaded from .env")
    model_name = st.text_input("Gemini model", value=ex.DEFAULT_MODEL,
                               help="'gemini-flash-latest' always points to Google's current Flash model.")
    if st.button("Show available models") and api_key:
        try:
            st.write(ex.list_models(api_key))
        except Exception as e:
            st.error(e)
    extra = st.text_area("Extra instructions for Gemini (optional)",
                         placeholder="e.g. Authority is SDO Civil, clause 3.2.1")
    st.divider()
    if find_soffice():
        st.caption("✅ LibreOffice found (PDF enabled)")
    else:
        st.warning("LibreOffice not found: you'll get DOCX only. Install LibreOffice for PDF.")


book = powers.load_book()


def rs(x) -> str:
    return "Full Powers" if x == powers.FULL else f"Rs. {x:,.0f}"


# ------------------------------------------------------------------ page: financial powers
if page == "📚 Financial powers":
    st.title("📚 Book of Financial Powers")
    st.caption(f"Read from `{powers.POWERS_FILE.name}`. Edit that file to add clauses or change limits; "
               "changes show up when the page reloads. Limits are per case; '—' means no power.")
    if not book.clauses:
        st.warning(f"No clauses found in {powers.POWERS_FILE}")
    rows = []
    for c in book.clauses:
        row = {"Clause": c.clause, "Nature": c.nature}
        for a in book.authorities:
            row[a.title] = c.limit_text(a.id)
        row["Yearly budget"] = "No limit" if c.yearly_budget is None else f"Rs. {c.yearly_budget:,.0f}"
        row["Note"] = c.note
        rows.append(row)
    st.dataframe(pd.DataFrame(rows), width="stretch", hide_index=True)
    st.caption("Authorities (lowest first): " +
               " → ".join(f"{a.title} ({a.book_level})" for a in book.authorities))
    st.stop()

# ------------------------------------------------------------------ page: approvals register
if page == "📒 Approvals register":
    st.title("📒 Approvals register")
    st.caption("Every noting you generate is listed here. Tick **Approved** when it is signed; only approved "
               "notings count against the clause's yearly budget (financial year 1 July – 30 June). A noting "
               "under several clauses counts each clause's share under that clause.")
    entries = powers.load_register()
    fys = sorted({powers.fy_of(e) for e in entries} | {powers.fiscal_year()}, reverse=True)
    fy = st.selectbox("Financial year", fys)
    shown = [e for e in entries if powers.fy_of(e) == fy]

    # budget summary
    summary = []
    for c in book.clauses:
        mine = [(e, a) for e in shown for cl, a in powers.parts_of(e) if cl == c.clause]
        if not mine and c.yearly_budget is None:
            continue
        used = sum(a for e, a in mine if e.get("approved"))
        pending = sum(a for e, a in mine if not e.get("approved"))
        summary.append({"Clause": c.clause, "Nature": c.nature,
                        "Yearly budget": "No limit" if c.yearly_budget is None else f"{c.yearly_budget:,.0f}",
                        "Approved": f"{used:,.0f}", "Pending": f"{pending:,.0f}",
                        "Remaining": "—" if c.yearly_budget is None else f"{c.yearly_budget - used:,.0f}"})
    st.subheader(f"Clause budgets, FY {fy}")
    st.dataframe(pd.DataFrame(summary), width="stretch", hide_index=True)

    st.subheader("Notings")
    if not shown:
        st.info("No notings in this financial year yet.")
        st.stop()
    titles = {a.id: a.title for a in book.authorities}
    df = pd.DataFrame([{
        "id": e["id"], "Approved": bool(e.get("approved")),
        "Approved on": dt.date.fromisoformat(e["approved_on"]) if e.get("approved_on") else None,
        "Created": e.get("created", "")[:16].replace("T", " "),
        "Clause": ", ".join(c for c, _ in powers.parts_of(e)),
        "Authority": titles.get(e.get("authority"), e.get("authority", "")),
        "Amount": e.get("amount", 0), "Subject": e.get("subject", ""), "File": e.get("file", ""),
        "Delete": False} for e in sorted(shown, key=lambda e: e.get("created", ""), reverse=True)])
    edited = st.data_editor(
        df, width="stretch", hide_index=True, key="register_editor",
        disabled=["id", "Created", "Clause", "Authority", "Amount", "Subject", "File"],
        column_config={"id": None,
                       "Approved on": st.column_config.DateColumn(format="DD.MM.YYYY"),
                       "Amount": st.column_config.NumberColumn(format="%,.0f"),
                       "Subject": st.column_config.TextColumn(width="large"),
                       "Delete": st.column_config.CheckboxColumn(help="Remove a noting that was a mistake")})
    if st.button("💾 Save changes", type="primary"):
        for _, r in edited.iterrows():
            if r["Delete"]:
                powers.delete_entry(r["id"])
            elif r["Approved"]:
                on = r["Approved on"] if isinstance(r["Approved on"], dt.date) else None
                powers.set_approved(r["id"], True, on)
            else:
                powers.set_approved(r["id"], False)
        st.success("Saved")
        st.rerun()
    st.stop()

# ------------------------------------------------------------------ header
st.title("📄 HESCO Document Maker")
kind = st.radio("Document type", list(DOC_TYPES), horizontal=True,
                format_func=lambda k: DOC_TYPES[k][0])
label, model_cls, build = DOC_TYPES[kind]

# ------------------------------------------------------------------ step 1: input
st.subheader("1. Photos")
c1, c2 = st.columns([3, 2])
with c1:
    files = st.file_uploader("Upload photos of the handwritten pages / bills (several allowed)",
                             type=["jpg", "jpeg", "png", "webp", "heic", "pdf"],
                             accept_multiple_files=True, key=f"up_{kind}")
    use_cam = st.toggle("Use camera instead", key=f"camtoggle_{kind}")
    cam = st.camera_input("Take a photo", key=f"cam_{kind}") if use_cam else None
with c2:
    if files:
        st.image([f for f in files if f.type.startswith("image")][:4], width=140)

b1, b2, b3, b4 = st.columns(4)
if b1.button("🔍 Read with Gemini", type="primary", disabled=not (files or cam)):
    images = [(f.getvalue(), f.type or "image/jpeg") for f in (files or [])]
    if cam:
        images.append((cam.getvalue(), "image/jpeg"))
    with st.spinner("Reading the pages… (10–40 seconds)"):
        try:
            data, warnings = ex.extract(kind, images, api_key=api_key, model_name=model_name,
                                        extra_instructions=extra)
            set_data(kind, data.model_dump(), warnings)
        except Exception as e:
            st.error(f"Gemini failed: {e}")
if b2.button("Start blank"):
    set_data(kind, blank(kind))
saved = b3.file_uploader("Open saved .json", type=["json"], key=f"json_{kind}",
                         label_visibility="collapsed")
if saved is not None and st.session_state.get(f"{kind}_loaded") != saved.file_id:
    st.session_state[f"{kind}_loaded"] = saved.file_id
    set_data(kind, model_cls.model_validate(json.loads(saved.getvalue())).model_dump())
    st.rerun()
if b4.button("Load example"):
    example = {"noting": "noting_29670.json", "labour": "labour_24810.json", "voucher": "voucher_103480.json"}[kind]
    set_data(kind, json.loads((ROOT / "examples" / example).read_text(encoding="utf-8")))

data = get_data(kind)
if not data:
    st.info("Upload photos and press **Read with Gemini**, or start blank.")
    st.stop()

for w in st.session_state.get(f"{kind}_warn", []):
    st.warning(f"Check: {w}")

# ------------------------------------------------------------------ step 2: review
st.subheader("2. Review and correct")
st.caption("Amounts, totals and 'Rupees … Only' are calculated automatically. "
           "Use **bold** for bold text. In notings, {AMOUNT} and {AMOUNT_SHORT} insert the total; "
           "{CLAUSE}, {NATURE} and {AUTHORITY} come from the clause(s) and authority chosen below the table.")
k = f"{kind}{ver(kind)}"


def paras_to_text(lst):
    return "\n\n".join(lst)


def text_to_paras(txt):
    return [p.strip() for p in re.split(r"\n\s*\n", txt or "") if p.strip()]


def num_cols(df, cols):
    for c in cols:
        df[c] = df[c].map(to_number)
    return df


if kind == "noting":
    data["subject"] = st.text_area("Subject", data["subject"], height=70, key=f"subj{k}")
    data["paragraphs_before"] = text_to_paras(st.text_area(
        "Paragraphs before the table (blank line between paragraphs; each becomes a numbered para)",
        paras_to_text(data["paragraphs_before"]), height=200, key=f"pb{k}"))

    rows = [{"section": s["title"], **i} for s in data["sections"] for i in s["items"]]
    df = pd.DataFrame(rows or [], columns=["section", "description", "quantity", "unit", "rate", "clause"])
    df["clause"] = df["clause"].fillna("")
    st.markdown("**Estimate items**: rows with the same *section* text are grouped under one heading "
                "(A, B, C…). Leave *section* empty if there's only one group. Leave the table empty for a "
                "lump-sum noting. *Clause* is only for notings under more than one clause: pick the clause an "
                "item falls under (e.g. 6.2 for purchased items, 10.20 for labour); leave it empty if the item "
                "falls under all the noting's clauses.")
    item_clauses = [""] + [c.clause for c in book.clauses]
    item_clauses += sorted({c for c in df["clause"] if c and c not in item_clauses})
    df = st.data_editor(df, num_rows="dynamic", width="stretch", key=f"items{k}",
                        column_config={
                            "section": st.column_config.TextColumn("Section / location", width="medium"),
                            "description": st.column_config.TextColumn("Description of item", width="large"),
                            "quantity": st.column_config.NumberColumn("Qty", min_value=0, format="%g"),
                            "unit": st.column_config.TextColumn("Unit", width="small"),
                            "rate": st.column_config.NumberColumn("Rate (Rs.)", min_value=0, format="%g"),
                            "clause": st.column_config.SelectboxColumn("Clause", options=item_clauses,
                                                                       width="small"),
                        })
    df = df.dropna(how="all", subset=["section", "description", "quantity", "unit", "rate"])
    sections = []
    for _, r in df.iterrows():
        if not str(r.get("description") or "").strip():
            continue
        title = str(r.get("section") or "").strip()
        if title in ("nan", "None"):
            title = ""
        if not sections or sections[-1]["title"] != title:
            sections.append({"title": title, "items": []})
        sections[-1]["items"].append({"description": str(r["description"]).strip(),
                                      "quantity": to_number(r["quantity"]),
                                      "unit": "" if pd.isna(r["unit"]) else str(r["unit"]),
                                      "rate": to_number(r["rate"]),
                                      "clause": "" if pd.isna(r["clause"]) else str(r["clause"]).strip()})
    data["sections"] = sections
    if not sections:
        data["lump_sum"] = st.number_input("Lump-sum amount (Rs.), used when there are no items",
                                           value=float(data.get("lump_sum") or 0), step=100.0, key=f"lump{k}")
    else:
        data["table_intro"] = st.text_input("Line above the table", data.get("table_intro") or
                                            "The estimated expenditure is as under:", key=f"ti{k}")
    data["paragraphs_after"] = text_to_paras(st.text_area(
        "Paragraphs after the table", paras_to_text(data["paragraphs_after"]), height=260, key=f"pa{k}"))

elif kind == "labour":
    c1, c2, c3 = st.columns(3)
    data["receiver_name"] = c1.text_input("Receiver name", data["receiver_name"], key=f"rn{k}")
    data["father_name"] = c2.text_input("Father's name (S/o)", data["father_name"], key=f"fn{k}")
    data["cnic"] = c3.text_input("CNIC (leave empty for blank line)", data["cnic"], key=f"cn{k}")
    c1, c2 = st.columns([1, 3])
    data["date"] = c1.text_input("Date (empty = blank)", data["date"], key=f"dt{k}")
    data["payer_text"] = c2.text_input("Received from", data["payer_text"], key=f"pt{k}")
    data["work_text"] = st.text_area("Against the labour charges for …", data["work_text"], height=70,
                                     key=f"wt{k}")
    df = pd.DataFrame(data["rows"], columns=["description", "labourers", "days", "rate"])
    df = st.data_editor(df, num_rows="dynamic", width="stretch", key=f"rows{k}",
                        column_config={
                            "description": st.column_config.TextColumn("Description of work", width="large"),
                            "labourers": st.column_config.NumberColumn("Labourers", min_value=0, format="%g"),
                            "days": st.column_config.NumberColumn("Days", min_value=0, format="%g"),
                            "rate": st.column_config.NumberColumn("Rate / day (Rs.)", min_value=0, format="%g"),
                        })
    df = df.dropna(how="all")
    data["rows"] = [{"description": str(r["description"] or "Labour charges"),
                     "labourers": to_number(r["labourers"]), "days": to_number(r["days"]),
                     "rate": to_number(r["rate"])} for _, r in df.iterrows()]
    data["payer_signature_name"] = st.text_input("Payer name (signature)", data["payer_signature_name"],
                                                 key=f"ps{k}")

else:  # voucher
    c1, c2, c3, c4 = st.columns(4)
    data["voucher_no"] = c1.text_input("Voucher No (empty = blank)", data["voucher_no"], key=f"vn{k}")
    data["dated"] = c2.text_input("Dated (empty = blank)", data["dated"], key=f"vd{k}")
    data["division"] = c3.text_input("Division", data["division"], key=f"dv{k}")
    data["sub_division"] = c4.text_input("Sub-Division", data["sub_division"], key=f"sd{k}")
    c1, c2 = st.columns(2)
    data["pay_by_me"] = c1.text_input("Pay by me", data["pay_by_me"], key=f"pm{k}")
    data["paid_through"] = c2.text_input("Received payment through", data["paid_through"], key=f"pth{k}")
    data["purpose"] = st.text_area("Purpose", data["purpose"], height=70, key=f"pp{k}")
    rows = [{"approval": g["description"], **e} for g in data["groups"] for e in g["entries"]]
    df = pd.DataFrame(rows or [], columns=["approval", "date", "cm_no", "firm", "amount"])
    st.markdown("**Bills**: rows with the same *approval* text are grouped into one S. No.")
    df = st.data_editor(df, num_rows="dynamic", width="stretch", key=f"bills{k}",
                        column_config={
                            "approval": st.column_config.TextColumn("Approval / description", width="large"),
                            "date": st.column_config.TextColumn("Date", width="small"),
                            "cm_no": st.column_config.TextColumn("CM#", width="small"),
                            "firm": st.column_config.TextColumn("M/s", width="large"),
                            "amount": st.column_config.NumberColumn("Amount (Rs.)", min_value=0, format="%g"),
                        })
    df = df.dropna(how="all")
    groups = []
    for _, r in df.iterrows():
        appr = "" if pd.isna(r["approval"]) else str(r["approval"]).strip()
        if not groups or groups[-1]["description"] != appr:
            groups.append({"description": appr, "entries": []})
        groups[-1]["entries"].append({"date": "" if pd.isna(r["date"]) else str(r["date"]),
                                      "cm_no": "-" if pd.isna(r["cm_no"]) else str(r["cm_no"]),
                                      "firm": "" if pd.isna(r["firm"]) else str(r["firm"]),
                                      "amount": to_number(r["amount"])})
    data["groups"] = groups
    data["signatory"] = st.text_input("Signatory", data["signatory"], key=f"sg{k}")

st.session_state[f"{kind}_data"] = data

# ------------------------------------------------------------------ totals check
try:
    doc = model_cls.model_validate(data)
except Exception as e:
    st.error(f"Some fields are invalid: {e}")
    st.stop()

with st.container(border=True):
    if kind == "noting" and doc.sections:
        lines = []
        for s in doc.sections:
            for i in s.items:
                lines.append({"Section": s.title, "Item": i.description, "Qty": i.quantity, "Rate": fmt(i.rate),
                              "Amount": fmt(i.amount), "Clause": i.clause or "all"})
        lines = pd.DataFrame(lines)
        if not any(i.clause for i in doc.items):
            lines = lines.drop(columns="Clause")
        st.dataframe(lines, width="stretch", hide_index=True)
    if kind == "labour" and doc.rows:
        st.dataframe(pd.DataFrame([{"Description": r.description, "Calc": f"{r.labourers:g} × {r.days:g} × {r.rate:g}",
                                    "Amount": fmt(r.amount)} for r in doc.rows]),
                     width="stretch", hide_index=True)
    st.markdown(f"### Total: Rs. {fmt(doc.total)}")
    st.caption(amount_in_words(doc.total))

# ------------------------------------------------------------------ financial powers (noting only)
if kind == "noting":
    with st.container(border=True):
        st.markdown("**Book of Financial Powers**")
        clause_opts = [c.clause for c in book.clauses]
        clause_opts += [c for c in data.get("clauses") or [] if c not in clause_opts]
        c1, c2 = st.columns(2)
        data["clauses"] = c1.multiselect(
            "Clause(s)", clause_opts, default=[c for c in data.get("clauses") or [] if c in clause_opts],
            key=f"cl{k}", placeholder="— choose —",
            help="Usually one. Choose more when the noting falls under several clauses, e.g. purchase of "
                 "items (6.2) together with labour (10.20), or administrative approval and technical sanction.",
            format_func=lambda x: f"{x} · {book.get(x).nature}" if book.get(x) else f"{x} (not in financial_powers.json)")
        doc = model_cls.model_validate(data)
        parts = doc.clause_parts()
        rid = data.get("register_id", "")
        auto = book.competent_all(parts, rid)
        auth_opts = [""] + [a.id for a in book.authorities]
        if data.get("authority") not in auth_opts:
            data["authority"] = ""
        single = book.get(parts[0][0]) if len(parts) == 1 else None
        data["authority"] = c2.selectbox(
            "Approving authority", auth_opts, index=auth_opts.index(data.get("authority") or ""),
            key=f"au{k}",
            format_func=lambda x: (f"Auto: {auto.title if auto else '____'}" if not x else
                                   f"{book.auth(x).title}" + (f" (up to {single.limit_text(x)})" if single else "")))

        extra_cl = [c for c in doc.clause_list if c not in data["clauses"]]
        if extra_cl:
            st.info(f"Clause {', '.join(extra_cl)} is set on some items, so it is cited in the noting too.")
        unused = [c for c in data["clauses"] if c not in dict(parts)]
        if unused:
            st.warning(f"No item falls under clause {', '.join(unused)} (every item has another clause), "
                       "so it is left out of the noting.")
        unknown = [c for c, _ in parts if not book.get(c)]
        if not parts:
            st.warning("Choose the clause. {CLAUSE}, {NATURE} and {AUTHORITY} will print as ____ until you do.")
        elif unknown:
            st.warning(f"Clause {', '.join(unknown)} is not in financial_powers.json, so the authority can't be "
                       "worked out. Add it to the file or choose another clause.")
        else:
            if len(parts) > 1:
                st.dataframe(pd.DataFrame([{
                    "Clause": c, "Nature": book.get(c).nature, "Amount (Rs.)": fmt(a),
                    "Lowest competent": getattr(book.competent(c, a, rid), "title", "none")}
                    for c, a in parts]), width="stretch", hide_index=True)
                untagged = [i for i in doc.items if not i.clause]
                if doc.items and untagged and len({a for _, a in parts}) > 1:
                    st.caption(f"{len(untagged)} item(s) without a clause count under every clause.")
            for clause_no, amt in parts:
                clause = book.get(clause_no)
                # authorities whose per-case limit is enough but whose own yearly limit is used up
                for a in book.authorities:
                    left = powers.yearly_left(clause, a.id, rid)
                    lim = clause.limits.get(a.id)
                    if left is not None and lim is not None and amt <= lim and amt > left:
                        st.warning(f"{a.title}: only Rs. {max(left, 0):,.0f} left of the yearly limit "
                                   f"Rs. {clause.yearly_limits[a.id]:,.0f} under clause {clause.clause} "
                                   f"(FY {powers.fiscal_year()}), so it can't approve Rs. {fmt(amt)} under it.")
            if data["authority"]:
                bad = [(c, a) for c, a in parts if not book.can_approve(c, data["authority"], a, rid)]
                for c, a in bad:
                    st.error(f"{book.auth(data['authority']).title} cannot approve Rs. {fmt(a)} under "
                             f"clause {c} (limit: {book.get(c).limit_text(data['authority'])}).")
                if not bad and auto and auto.id != data["authority"]:
                    st.info(f"Lower authority {auto.title} could already approve this noting.")
            elif auto:
                under = f"clause {parts[0][0]}" if len(parts) == 1 else "every clause cited"
                st.success(f"{auto.title} is the lowest authority competent for Rs. {fmt(doc.total)} under {under}.")
            else:
                for c, a in parts:
                    if book.competent(c, a, rid) is None:
                        clause = book.get(c)
                        st.error(f"None of the listed authorities can approve Rs. {fmt(a)} under clause {c}. "
                                 "Limits: " + ", ".join(f"{x.title} {clause.limit_text(x.id)}"
                                                        for x in book.authorities if x.id in clause.limits)
                                 + (f". {clause.note}" if clause.note else ""))
            for clause_no, amt in parts:
                clause = book.get(clause_no)
                if clause.note:
                    st.caption(f"Book note, clause {clause.clause}: {clause.note}")
                if clause.yearly_budget is not None:
                    used = powers.used_budget(clause.clause, exclude_id=rid)
                    left = clause.yearly_budget - used
                    st.progress(min(used / clause.yearly_budget, 1.0) if clause.yearly_budget else 1.0,
                                text=f"FY {powers.fiscal_year()} budget for clause {clause.clause}: "
                                     f"Rs. {used:,.0f} approved of Rs. {clause.yearly_budget:,.0f} "
                                     f"(Rs. {left:,.0f} left)")
                    if amt > left:
                        st.error(f"Rs. {fmt(amt)} under clause {clause.clause} is more than the Rs. {left:,.0f} "
                                 "left in its yearly budget.")
                else:
                    st.caption(f"Clause {clause.clause} has no yearly budget limit.")
    st.session_state[f"{kind}_data"] = data
    doc = model_cls.model_validate(data)

# ------------------------------------------------------------------ step 3: generate
st.subheader("3. Generate")
if st.button("📝 Make DOCX + PDF", type="primary"):
    stamp = dt.datetime.now().strftime("%Y%m%d-%H%M")
    if kind == "noting":
        name = f"NS_{slug(doc.subject)}_{int(doc.total)}"
    elif kind == "labour":
        name = f"{slug(doc.receiver_name, 20)}_payment_receipt_{int(doc.total)}"
    else:
        payee = re.sub(r"^(Mr|Mrs|Ms)\.?\s*", "", doc.pay_by_me.split("/")[0])
        name = f"FS_{slug(payee, 20)}_{int(doc.total)}"
    folder = OUT / dt.date.today().isoformat()
    folder.mkdir(parents=True, exist_ok=True)
    base = folder / f"{name}_{stamp}"
    with st.spinner("Making DOCX…"):
        docx_path = build(doc, base.with_suffix(".docx"))
    if kind == "noting":
        auth_id = getattr(powers.approver(book, doc.clause_parts(), doc.authority, doc.register_id), "id", "")
        doc.register_id = data["register_id"] = powers.record(
            doc.register_id, parts=doc.clause_parts(), authority=auth_id, amount=doc.total,
            subject=doc.subject, file=str(Path(docx_path).relative_to(OUT)))
    base.with_suffix(".json").write_text(doc.model_dump_json(indent=2), encoding="utf-8")
    pdf_path = None
    if find_soffice():
        with st.spinner("Making PDF…"):
            try:
                pdf_path = docx_to_pdf(docx_path)
            except Exception as e:
                st.error(f"PDF failed: {e}")
    st.session_state[f"{kind}_files"] = (str(docx_path), str(pdf_path) if pdf_path else None,
                                         str(base.with_suffix(".json")))

files_ready = st.session_state.get(f"{kind}_files")
if files_ready:
    docx_path, pdf_path, json_path = files_ready
    c1, c2, c3 = st.columns(3)
    c1.download_button("⬇️ DOCX", Path(docx_path).read_bytes(), file_name=Path(docx_path).name,
                       mime="application/vnd.openxmlformats-officedocument.wordprocessingml.document")
    if pdf_path:
        c2.download_button("⬇️ PDF", Path(pdf_path).read_bytes(), file_name=Path(pdf_path).name,
                           mime="application/octet-stream")  # generic type: browsers save it instead of opening a viewer tab
    c3.download_button("⬇️ Data (.json, to edit later)", Path(json_path).read_bytes(),
                       file_name=Path(json_path).name, mime="application/json")
    st.success(f"Saved in {Path(docx_path).parent}")

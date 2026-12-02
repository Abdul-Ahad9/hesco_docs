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
                          "The total estimated expenditure for the above-mentioned works comes to {AMOUNT}.",
                          "As per the **Book of Financial Powers of Distribution Companies**, vide "
                          "**Clause {CLAUSE}**, the **{AUTHORITY}** is competent to accord approval for {NATURE} "
                          "within the delegated financial powers.",
                          "In view of the above, the case is submitted for kind approval of the **{AUTHORITY}** "
                          "for carrying out the above-mentioned works at an estimated cost of {AMOUNT_SHORT}, "
                          "please.",
                          "**Payment may be claimed/received through Hand Receipt against the said expenditure.**",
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
               "notings count against the clause's yearly budget (financial year 1 July – 30 June).")
    entries = powers.load_register()
    fys = sorted({powers.fy_of(e) for e in entries} | {powers.fiscal_year()}, reverse=True)
    fy = st.selectbox("Financial year", fys)
    shown = [e for e in entries if powers.fy_of(e) == fy]

    # budget summary
    summary = []
    for c in book.clauses:
        mine = [e for e in shown if e.get("clause") == c.clause]
        if not mine and c.yearly_budget is None:
            continue
        used = sum(e["amount"] for e in mine if e.get("approved"))
        pending = sum(e["amount"] for e in mine if not e.get("approved"))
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
        "Created": e.get("created", "")[:16].replace("T", " "), "Clause": e.get("clause", ""),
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
           "{CLAUSE}, {NATURE} and {AUTHORITY} come from the clause and authority chosen below the table.")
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
    df = pd.DataFrame(rows or [], columns=["section", "description", "quantity", "unit", "rate"])
    st.markdown("**Estimate items**: rows with the same *section* text are grouped under one heading "
                "(A, B, C…). Leave *section* empty if there's only one group. Leave the table empty for a "
                "lump-sum noting.")
    df = st.data_editor(df, num_rows="dynamic", width="stretch", key=f"items{k}",
                        column_config={
                            "section": st.column_config.TextColumn("Section / location", width="medium"),
                            "description": st.column_config.TextColumn("Description of item", width="large"),
                            "quantity": st.column_config.NumberColumn("Qty", min_value=0, format="%g"),
                            "unit": st.column_config.TextColumn("Unit", width="small"),
                            "rate": st.column_config.NumberColumn("Rate (Rs.)", min_value=0, format="%g"),
                        })
    df = df.dropna(how="all")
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
                                      "rate": to_number(r["rate"])})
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
                              "Amount": fmt(i.amount)})
        st.dataframe(pd.DataFrame(lines), width="stretch", hide_index=True)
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
        clause_opts = [""] + [c.clause for c in book.clauses]
        if data.get("clause") and data["clause"] not in clause_opts:
            clause_opts.append(data["clause"])
        c1, c2 = st.columns(2)
        data["clause"] = c1.selectbox(
            "Clause", clause_opts, index=clause_opts.index(data.get("clause") or ""), key=f"cl{k}",
            format_func=lambda x: "— choose —" if not x else
            (f"{x} · {book.get(x).nature}" if book.get(x) else f"{x} (not in financial_powers.json)"))
        clause = book.get(data["clause"])
        rid = data.get("register_id", "")
        auto = book.competent(data["clause"], doc.total, rid)
        auth_opts = [""] + [a.id for a in book.authorities]
        if data.get("authority") not in auth_opts:
            data["authority"] = ""
        data["authority"] = c2.selectbox(
            "Approving authority", auth_opts, index=auth_opts.index(data.get("authority") or ""),
            key=f"au{k}",
            format_func=lambda x: (f"Auto: {auto.title if auto else '____'}" if not x else
                                   f"{book.auth(x).title}" + (f" (up to {clause.limit_text(x)})" if clause else "")))

        if not data["clause"]:
            st.warning("Choose the clause. {CLAUSE}, {NATURE} and {AUTHORITY} will print as ____ until you do.")
        elif not clause:
            st.warning(f"Clause {data['clause']} is not in financial_powers.json, so the authority can't be "
                       "worked out. Add it to the file or choose another clause.")
        else:
            # authorities whose per-case limit is enough but whose own yearly limit is used up
            for a in book.authorities:
                left = powers.yearly_left(clause, a.id, rid)
                lim = clause.limits.get(a.id)
                if left is not None and lim is not None and doc.total <= lim and doc.total > left:
                    st.warning(f"{a.title}: only Rs. {max(left, 0):,.0f} left of the yearly limit "
                               f"Rs. {clause.yearly_limits[a.id]:,.0f} under clause {clause.clause} "
                               f"(FY {powers.fiscal_year()}), so it can't approve this noting.")
            if data["authority"]:
                if not book.can_approve(clause.clause, data["authority"], doc.total, rid):
                    st.error(f"{book.auth(data['authority']).title} cannot approve Rs. {fmt(doc.total)} under "
                             f"clause {clause.clause} (limit: {clause.limit_text(data['authority'])}).")
                elif auto and auto.id != data["authority"]:
                    st.info(f"Lower authority {auto.title} could already approve this amount.")
            elif auto:
                st.success(f"{auto.title} is the lowest authority competent for Rs. {fmt(doc.total)} "
                           f"under clause {clause.clause}.")
            else:
                st.error(f"None of the listed authorities can approve Rs. {fmt(doc.total)} under clause "
                         f"{clause.clause}. Limits: " + ", ".join(
                             f"{a.title} {clause.limit_text(a.id)}" for a in book.authorities
                             if a.id in clause.limits) + (f". {clause.note}" if clause.note else ""))
            if clause.note:
                st.caption(f"Book note: {clause.note}")

            if clause.yearly_budget is not None:
                used = powers.used_budget(clause.clause, exclude_id=data.get("register_id", ""))
                left = clause.yearly_budget - used
                st.progress(min(used / clause.yearly_budget, 1.0) if clause.yearly_budget else 1.0,
                            text=f"FY {powers.fiscal_year()} budget for clause {clause.clause}: "
                                 f"Rs. {used:,.0f} approved of Rs. {clause.yearly_budget:,.0f} "
                                 f"(Rs. {left:,.0f} left)")
                if doc.total > left:
                    st.error(f"This noting (Rs. {fmt(doc.total)}) is more than the Rs. {left:,.0f} left in the "
                             f"yearly budget for clause {clause.clause}.")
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
        auth_id = doc.authority or (getattr(book.competent(doc.clause, doc.total, doc.register_id), "id", ""))
        doc.register_id = data["register_id"] = powers.record(
            doc.register_id, clause=doc.clause, authority=auth_id, amount=doc.total,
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

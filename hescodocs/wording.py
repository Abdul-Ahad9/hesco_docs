"""Ready-made official wording to start a noting from, and checks that catch slips before printing."""
from __future__ import annotations

import datetime as dt
import re
from typing import List

from .models import HandReceipt, LabourReceipt, Noting
from .money import fmt, to_number

COMPETENCY = ("As per the **Book of Financial Powers of Distribution Companies**, vide **Clause {CLAUSE}**, the "
              "**{AUTHORITY}** is competent to accord approval for {NATURE} within the delegated financial powers.")
HAND_RECEIPT = "**Payment against the said expenditure may be claimed through Hand Receipt.**"
TODO = "[…]"     # a gap to fill in


def _noting(subject, before, cost, request, clauses=(), sections=None) -> dict:
    return Noting(subject=subject, clauses=list(clauses), paragraphs_before=before,
                  sections=sections or [{"title": "", "items": []}],
                  paragraphs_after=[cost, COMPETENCY,
                                    "In view of the above, the case is submitted for kind approval of the "
                                    f"**{{AUTHORITY}}** for {request} at an estimated cost of {{AMOUNT_SHORT}}, please.",
                                    HAND_RECEIPT]).model_dump()


# name -> data. […] marks what has to be filled in.
STARTERS = {
    "General (blank)": _noting(
        "APPROVAL FOR […]",
        ["It is submitted that […].",
         "Accordingly, a physical inspection was carried out and it was observed that […]."],
        "The total cost of the above-mentioned works is estimated at {AMOUNT}.",
        "carrying out the above-mentioned works"),
    "Repair of quarter / building": _noting(
        "APPROVAL FOR REPAIR AND MAINTENANCE OF […], POWER WING COLONY, HESCO HYDERABAD",
        ["It is submitted that the allottee of […], Power Wing Colony, HESCO Hyderabad, has reported […] and has "
         "requested that the necessary repair be carried out (copy of application enclosed).",
         "Accordingly, the site was inspected and it was observed that […]. The repair is necessary to keep the "
         "premises in a habitable condition and to prevent further damage to the building. The estimate has been "
         "prepared on the basis of actual site requirements and prevailing local market rates."],
        "The total cost of the above-mentioned repair and maintenance works is estimated at {AMOUNT}.",
        "carrying out the above-mentioned repair and maintenance works at […], Power Wing Colony, HESCO Hyderabad,"),
    "Repair of water pump / motor": _noting(
        "APPROVAL FOR REPAIR OF WATER SUPPLY PUMP INSTALLED AT […], POWER WING COLONY, HESCO HYDERABAD",
        ["It is submitted that the Pump Operator has reported a fault in the water supply pump installed at […], "
         "Power Wing Colony, HESCO Hyderabad, and has requested its repair (copy of application enclosed).",
         "Accordingly, the pump was inspected through a mechanic of the concerned trade. It was observed that […]. "
         "The pump requires immediate repair in order to maintain an uninterrupted water supply to the residents "
         "of the Colony."],
        "The estimated cost of the repair work, inclusive of labour and service charges and worked out as per "
        "prevailing local market rates, comes to {AMOUNT}.",
        "the repair of the water supply pump installed at […], Power Wing Colony, HESCO Hyderabad,",
        clauses=["3.2.1"]),
    "Purchase of items": _noting(
        "APPROVAL FOR PURCHASE OF […] FOR […], POWER WING COLONY, HESCO HYDERABAD",
        ["It is submitted that […] are required for […], Power Wing Colony, HESCO Hyderabad.",
         "The said items are not available in stock and are required for immediate use at site. The rates have been "
         "obtained from the local market, and the quantities are based on actual requirement."],
        "The total cost of the above-mentioned items is estimated at {AMOUNT}.",
        "the purchase of the above-mentioned items from the local market"),
    "Water supply / sewerage line": _noting(
        "APPROVAL FOR REPAIR OF DAMAGED […] PIPELINE AT […], HESCO HYDERABAD",
        ["It is submitted that the […] pipeline at […] has been damaged, owing to which […].",
         "Accordingly, the site was inspected and it was observed that a length of about […] Rft requires "
         "replacement, including excavation, laying, jointing and refilling. The work is necessary to restore the "
         "service and to avoid inconvenience to the residents."],
        "The total cost of the work, inclusive of material and labour charges, is estimated at {AMOUNT}.",
        "the repair of the […] pipeline at […]",
        sections=[{"title": "Material", "items": []}, {"title": "Labour Charges", "items": []}]),
}


# ---------------------------------------------------------------- checks
_INFORMAL = {
    r"\b(?:I(?= [a-z])|[Ww]e|[Mm]y|[Oo]ur|[Yy]ou|[Yy]our)\b": "use “the undersigned” or “this office” instead of I / we / you",
    r"\b\w+(?:n't|n’t|'re|’re|'ve|’ve|'ll|’ll)\b": "write contractions in full",
    r"\bnot working\b|\bbroken\b|\bbad condition\b": "“has become unserviceable” or “requires repair” reads better",
    r"\bexpenditures? (?:are|were|have)\b|\bexpenditures\b": "“expenditure” is normally singular",
    r"\bdue to the reason\b|\bthe reason is because\b": "“because” is enough",
    r"\bdo the needful\b": "say exactly what is requested",
    r"\bkindly .*\bplease\b": "use either “kindly” or “please”, not both",
}


def _phrases(texts: List[str]) -> List[str]:
    out = []
    joined = re.sub(r"\{[A-Z_]+\}|\*", "", "\n".join(texts))
    for pat, tip in _INFORMAL.items():
        m = re.search(pat, joined) if "[Ww]e" in pat else re.search(pat, joined, re.I)
        if m:
            out.append(f"Wording: “{m.group(0).strip()[:40]}” – {tip}.")
    return out


def _gaps(texts: List[str]) -> List[str]:
    n = sum(t.count(TODO) for t in texts)
    return [f"{n} gap{'s' if n > 1 else ''} marked {TODO} still to be filled in."] if n else []


def check_noting(m: Noting) -> List[str]:
    before, after = m.paragraphs_before, m.paragraphs_after
    texts = [m.subject, *before, *after, *(s.title for s in m.sections)]
    out = _gaps(texts)
    if not re.sub(r"(?i)approval for|\W|\[…\]", "", m.subject):
        out.append("The subject is empty.")
    if m.total <= 0:
        out.append("The total is zero: add items or a lump-sum amount.")
    for i in m.items:
        if i.amount <= 0:
            out.append(f"Item “{i.description}” has no quantity or rate.")
    if after and not any("{AMOUNT" in t for t in after):
        out.append("The paragraphs after the table never state the amount. Use {AMOUNT} or {AMOUNT_SHORT}.")
    known = {round(m.total), *(round(s.total) for s in m.sections), *(round(i.amount) for i in m.items),
             *(round(i.rate) for i in m.items), *(round(a) for _, a in m.clause_parts())}
    for t in before + after:
        for a in re.findall(r"\bRs\.?\s*(\d[\d,]*(?:\.\d+)?)", t):
            if round(to_number(a)) not in known:
                out.append(f"The text says Rs. {a}, but the total is Rs. {fmt(m.total)}. "
                           "Use {AMOUNT} so that it always matches.")
    for t in before + after:
        for tok in re.findall(r"\{[^{}]*\}", t):
            if tok not in ("{AMOUNT}", "{AMOUNT_SHORT}", "{CLAUSE}", "{NATURE}", "{AUTHORITY}"):
                out.append(f"{tok} is not a known token and will be printed as it is.")
    return out + _phrases(before + after)


def clean_cnic(text: str) -> str:
    """'4130112345671' -> '41301-1234567-1'. Anything else is left as typed."""
    d = re.sub(r"[\s-]", "", text or "")
    return f"{d[:5]}-{d[5:12]}-{d[12]}" if re.fullmatch(r"\d{13}", d) else (text or "").strip()


def check_labour(m: LabourReceipt) -> List[str]:
    out = _gaps([m.work_text])
    if not m.receiver_name.strip():
        out.append("The receiver’s name is empty.")
    if not m.father_name.strip():
        out.append("The father’s name is empty.")
    if not m.work_text.strip():
        out.append("Say what the labour charges are for.")
    if m.cnic.strip() and not re.fullmatch(r"\d{5}-\d{7}-\d", clean_cnic(m.cnic)):
        out.append("The CNIC should have 13 digits (41301-1234567-1).")
    if m.total <= 0:
        out.append("The total is zero: fill in number, days and rate.")
    from .models import WORKERS
    for n, r in enumerate(m.rows, 1):
        if r.amount <= 0 and m.total > 0:
            out.append(f"Row {n} ({r.description}): the number or the rate is missing.")
        if to_number(r.days) == 0 and r.unit in WORKERS and r.amount > 0:
            out.append(f"Row {n}: no days given, so it is counted as {fmt(r.amount)} for the whole job.")
    if m.table == "no" and len(m.rows) > 1:
        out.append("The table is switched off, so the separate rows will not be shown in the receipt.")
    return out + _phrases([m.work_text])


def _date(s: str):
    m = re.fullmatch(r"\s*(\d{1,2})[./-](\d{1,2})[./-](\d{2}|\d{4})\s*", s or "")
    if not m:
        return None
    d, mo, y = map(int, m.groups())
    try:
        return dt.date(y + 2000 if y < 100 else y, mo, d)
    except ValueError:
        return None


def check_voucher(m: HandReceipt, claimed: dict | None = None, approved: dict | None = None) -> List[str]:
    """claimed: library.claimed_bills(); approved: {register_id: approved amount}."""
    from .library import bill_key
    out, seen, again = [], set(), {}
    if m.total <= 0:
        out.append("The total is zero: add the bills.")
    for n, g in enumerate(m.groups, 1):
        if g.entries and not g.description.strip():
            out.append(f"Approval {n} has no description"
                       + (", so its bills will be printed under the approval above it." if n > 1 else "."))
        limit = (approved or {}).get(g.register_id)
        if limit is not None and g.total > limit + 0.5:
            out.append(f"Approval {n}: the bills come to Rs. {fmt(g.total)}, more than the approved Rs. {fmt(limit)}.")
        for e in g.entries:
            name = e.firm.replace("*", "") or "a bill"
            if not e.firm.strip():
                out.append(f"Approval {n}: a bill of Rs. {fmt(e.amount)} has no vendor (M/s).")
            if e.amount <= 0:
                out.append(f"Approval {n}: {name} has no amount.")
            if not e.date.strip():
                out.append(f"Approval {n}: {name} has no date.")
            elif _date(e.date) is None:
                out.append(f"Approval {n}: check the date “{e.date}” of {name}.")
            short = name.split(",")[0] + (f" (CM# {e.cm_no})" if e.cm_no.strip("- ") else f" (Rs. {fmt(e.amount)})")
            key = bill_key(e.model_dump())
            if key and key in seen:
                out.append(f"{short}: this bill is entered twice in this voucher.")
            elif key and claimed and key in claimed:
                again.setdefault(claimed[key].path.stem, (claimed[key], []))[1].append(short)
            seen.add(key)
    for d, bills in again.values():
        out.append(f"Already claimed in the voucher saved on {dt.date.fromisoformat(d.updated[:10]):%d.%m.%Y} "
                   f"(Rs. {fmt(d.amount)}): {', '.join(bills)}.")
    return out


# ---------------------------------------------------------------- noting subject -> voucher text
_SMALL = {"a", "an", "and", "at", "by", "for", "from", "in", "of", "on", "or", "the", "to", "with", "along", "near"}
_KEEP = {"HESCO", "WAPDA", "KV", "HP", "SDO", "XEN", "CWD", "BOD", "AC", "GI", "PVC", "UPVC", "HDPE", "CEO", "RTC",
         "CCTV", "IT", "LED", "NTDC", "GSO", "GSC", "CTC", "II", "III", "IV", "RCC", "PCC"}


def nice_case(subject: str) -> str:
    """'APPROVAL FOR REPAIR OF PUMP AT 132 KV COLONY' -> 'Approval for Repair of Pump at 132 KV Colony'."""
    def word(w, first):
        core = re.sub(r"[^A-Za-z]", "", w)
        if core in _KEEP or re.search(r"\d", w) or re.fullmatch(r"(?:[A-Z]\.)+,?", w):
            return w
        if core.lower() in _SMALL and not first:
            return w.lower()
        return re.sub(r"[A-Za-z]+(?:['’][A-Za-z]+)?", lambda m: m.group(0).capitalize(), w)
    return " ".join(word(w, i == 0) for i, w in enumerate((subject or "").split()))

"""The writing assistant: drafts notings, carries out instructions, reviews, and shortens to one page.

The AI never returns a whole changed document. It returns EDITS to named places ("paragraphs_after.1"), so
everything the user did not ask about stays exactly as it is, each change can be shown and taken back on its
own, and any figure that nobody gave can be pointed out.
"""
from __future__ import annotations

import datetime as dt
import json
import math
import re
from typing import List, Literal

from pydantic import BaseModel, Field

from . import DOC_TYPES, library, llm, powers
from .models import LabourRow, NotingItem, NotingSection, VoucherEntry, VoucherGroup
from .money import amount_in_words, fmt, to_number

# ================================================================== how to write
ROLE = """
You are the senior office superintendent of a civil works sub-division of HESCO (Hyderabad Electric Supply
Company), a public-sector company of Pakistan, with thirty years of drafting notings that pass through the SDO, the
Executive Engineer, the Manager and Audit without an objection. You help a supervisor who is not a trained writer.
Think about what the approving officer and, years later, an auditor will ask, and make the paper answer it.
"""

NOTING_STYLE = """
A GOOD NOTING tells the case in this order, one step in each numbered paragraph:
 1. What happened: who reported or requested what, where, and by which reference, if given.
 2. What was found: the inspection and the condition observed, in concrete terms (which part, what fault).
 3. Why it must be done: the consequence for the residents, the supply, safety or the building if it is not.
 4. What it costs and how the estimate was arrived at (actual site requirement, prevailing market rates).
 5. Who may approve it, under which clause.
 6. Exactly what approval is sought, for what work, where, at what cost.
Steps 1 to 3 come before the estimate table, 4 to 6 after it. A simple case needs fewer paragraphs, not padding.

NARRATION
- Each paragraph follows from the one before: reported -> inspected -> found -> therefore necessary -> estimated ->
  approval sought. Link them with "Accordingly," "In this regard," "In view of the above," but do not start two
  paragraphs with the same word.
- Name the work and the place in full once; afterwards "the said pump", "the premises".
- Say things once. Do not repeat in the request what the background already said, except the work and the place.
- Measured, factual tone: "has become unserviceable", "requires immediate repair", "was found damaged".
  No exaggeration, no pleading, no praise, no emotional words.

LANGUAGE
- Formal, impersonal official English in the third person ("the undersigned"); never I, we, you, our.
- Past tense for what was done, present perfect for the condition found, present for the request.
- 1 to 3 sentences a paragraph, sentences under about 35 words. Correct articles and agreement.
- "expenditure" is singular. Quantities as "02 Nos.". Dates as dd.mm.yyyy. Designations in capitals.
- Avoid: "do the needful", "the same" as a pronoun, "due to the reason that", "kindly ... please", "duly" as filler,
  "it is worth mentioning that" and any other phrase that carries no fact.

TOKENS. {AMOUNT} (figure and words), {AMOUNT_SHORT}, {CLAUSE}, {NATURE}, {AUTHORITY} are filled in by the program.
Use them for the total, the clause and the approving authority; never type those yourself. Keep the wording
"vide **Clause {CLAUSE}**" and "accord approval for {NATURE}". Mark bold with **...**, sparingly.
"""

TRUTH = """
TRUTH COMES FIRST. This is a government record and people sign it.
- Never invent a fact: no names, dates, reference numbers, quantities, measurements, quotations, inspections,
  directions or verifications that the user, the photo or the document did not give.
- If a sentence needs a fact you do not have, write […] in its place and say in your reply what is missing.
- Do not cite rules, PPRA provisions, circulars or audit paragraphs that were not given to you.

ACCOUNTABILITY AND AUDIT. When the user wants an officer (SDO, XEN, Manager ...) to share the responsibility, or the
noting to stand up in audit, do it by putting the true process on record, not by blaming anyone and not by claiming
something happened that you were not told:
- State the basis of the estimate, the necessity, and that quantities follow actual site requirement.
- Place the decision where it belongs, in words that are true when the officer signs, e.g. "The estimate is submitted
  through the Sub-Divisional Officer for scrutiny of quantities and rates, and is placed before the Executive Engineer
  (CWD) for satisfaction as to the necessity of the work and the reasonableness of the rates before approval is
  accorded." or "The work shall be executed after approval, and the bills shall be verified by the Sub-Divisional
  Officer before payment is claimed."
- Only write that an officer HAS inspected, directed, verified or agreed if the user or the document says so. If that
  would be useful, propose it in your reply as something to confirm.
- Recommend documents that audit asks for (application, site photographs, market rates, stock non-availability) only in
  your reply, or as "enclosed" when the user says they are attached.
"""

OTHER_STYLE = """
This document is a payment receipt / voucher, not a noting: keep its wording short, factual and formal. The work text of
a labour receipt follows "labour charges for" and starts with a verb in -ing. Descriptions in a voucher name the
approval they belong to ("Approval for purchase of ... for ..."). Never change names, dates, bill numbers or amounts
unless the user tells you to.
"""


def _system(kind: str) -> str:
    standing = _standing()
    return ROLE + (NOTING_STYLE if kind == "noting" else OTHER_STYLE) + TRUTH + (
        f"\nSTANDING INSTRUCTIONS OF THIS OFFICE (always follow):\n{standing}\n" if standing else "")


def _standing() -> str:
    from . import config
    return config.get("standing")


# ================================================================== what the AI returns
class Edit(BaseModel):
    op: Literal["replace", "insert_before", "insert_after", "append", "delete"]
    path: str = Field(description="A path exactly as listed in the document, e.g. paragraphs_before.1")
    text: str = Field(description="The new text. For a table row or a whole section: a JSON object with its fields. "
                                  "Empty for delete.")
    why: str = Field(description="A few plain words for the user on why this is better")


class Assist(BaseModel):
    reply: str = Field(description="One to three short, plain sentences to the user: what you did, and any fact that "
                                   "is missing or must be confirmed. In the user's language.")
    edits: List[Edit]


class Finding(BaseModel):
    title: str = Field(description="The problem in at most ten plain words")
    why: str = Field(description="One sentence: what the officer or an auditor would object to")
    importance: Literal["must", "should", "could"]
    edits: List[Edit] = Field(description="The changes that solve it. Empty if only the user can solve it, "
                                          "e.g. a missing fact")


class Review(BaseModel):
    verdict: str = Field(description="One sentence on how ready the document is")
    findings: List[Finding]


class Draft(BaseModel):
    subject: str
    clauses: List[str]
    paragraphs_before: List[str]
    paragraphs_after: List[str]
    item_names: List[str] = Field(description="The item descriptions in the same number and order as given, with "
                                              "trade names and spelling corrected")
    missing: List[str] = Field(description="Facts the user should add or confirm, in plain words. Empty if none")


# ================================================================== the document as the AI sees it
FIELDS = {
    "noting": ("subject", "table_intro", "lump_sum", "prepared_by"),
    "labour": ("date", "receiver_name", "father_name", "cnic", "payer_text", "work_text", "payer_signature_name",
               "statement", "closing", "table"),
    "voucher": ("voucher_no", "dated", "division", "sub_division", "pay_by_me", "paid_through", "purpose", "signatory"),
}
ROWS = {  # list path pattern -> model of one row
    r"sections": NotingSection, r"sections\.\d+\.items": NotingItem, r"rows": LabourRow,
    r"groups": VoucherGroup, r"groups\.\d+\.entries": VoucherEntry,
}
TEXT_LISTS = {"noting": ("paragraphs_before", "paragraphs_after"), "labour": (), "voucher": ()}


def outline(kind: str, data: dict) -> str:
    """Every place that can be edited, with its path."""
    out = []

    def add(path, v):
        out.append(f"{path}: {v if isinstance(v, str) else json.dumps(v, ensure_ascii=False)}")

    def rows(path, items):
        for i, x in enumerate(items):
            add(f"{path}.{i}", x)
        if not items:
            out.append(f"{path}: (empty list)")
    if kind == "noting":
        add("subject", data["subject"])
        rows("paragraphs_before", data["paragraphs_before"])
        add("table_intro", data["table_intro"])
        for i, s in enumerate(data["sections"]):
            add(f"sections.{i}.title", s["title"])
            rows(f"sections.{i}.items", s["items"])
        if not data["sections"]:
            out.append("sections: (empty list)")
        add("lump_sum", data["lump_sum"])
        rows("paragraphs_after", data["paragraphs_after"])
        add("clauses", ", ".join(data["clauses"]))
        add("authority", data["authority"] or "(automatic: lowest competent)")
        add("prepared_by", data["prepared_by"])
    else:
        for f in FIELDS[kind]:
            add(f, data[f])
        if kind == "labour":
            rows("rows", data["rows"])
        else:
            for i, g in enumerate(data["groups"]):
                add(f"groups.{i}.description", g["description"])
                rows(f"groups.{i}.entries", g["entries"])
    return "\n".join(out)


def _context(kind: str, data: dict) -> str:
    m = DOC_TYPES[kind][1].model_validate(data)
    lines = [f"Today: {dt.date.today():%d.%m.%Y}",
             f"Total worked out by the program: Rs. {fmt(m.total)} ({amount_in_words(m.total)})"]
    if kind == "noting":
        book = powers.load_book()
        parts = m.clause_parts()
        r = powers.resolve(book, parts, m.authority, m.register_id, m.total)
        chain = m.signatories or powers.signature_chain(book, parts, m.authority, m.register_id) or []
        lines += [f"Clause: {r['clause']}: {r['nature']}", f"Approving authority: {r['authority']}",
                  f"Signature block: {', '.join([m.prepared_by, *chain])}",
                  "Paragraphs print numbered 1, 2, 3 ... : paragraphs_before first, then paragraphs_after going on "
                  f"with number {len(m.paragraphs_before) + 1}."]
    return "\n".join(lines)


# ================================================================== applying edits
class EditError(ValueError):
    pass


def _allowed(kind: str, path: str) -> str:
    """-> 'text' (a field), 'row' (a table row / section), 'list'; raises EditError for anything else."""
    if path in FIELDS[kind]:
        return "text"
    if kind == "noting" and path in ("clauses", "authority"):
        return "text"
    for name in TEXT_LISTS[kind]:
        if path == name:
            return "list"
        if re.fullmatch(name + r"\.\d+", path):
            return "row"
    top = {"noting": "sections", "labour": "rows", "voucher": "groups"}[kind]
    if path.split(".")[0] == top:
        for pat, model in ROWS.items():
            if re.fullmatch(pat, path):
                return "list"
            if re.fullmatch(pat + r"\.\d+", path):
                return "row"
            m = re.fullmatch(pat + r"\.\d+\.(\w+)", path)
            if m and m.group(1) in model.model_fields and m.group(1) not in ("items", "entries", "register_id"):
                return "text"
    raise EditError(f"unknown place {path}")


def _find(data, path: str):
    cur = data
    for p in path.split("."):
        try:
            cur = cur[int(p)] if isinstance(cur, list) else cur[p]
        except (KeyError, IndexError, ValueError) as e:
            raise EditError(f"there is no {path}") from e
    return cur


def _row_model(list_path: str):
    return next((m for pat, m in ROWS.items() if re.fullmatch(pat, list_path)), None)


def _value(list_path: str, text: str, old=None):
    """New list element from the AI's text."""
    model = _row_model(list_path)
    if model is None:
        if not text.strip():
            raise EditError("empty paragraph")
        return " ".join(text.split())
    try:
        obj = json.loads(text)
        if not isinstance(obj, dict):
            raise ValueError
    except ValueError:
        obj = {"description" if "description" in model.model_fields else "title": text}
    for f in ("quantity", "rate", "amount", "labourers", "days"):
        if f in obj:
            obj[f] = to_number(obj[f])
    blank = {NotingItem: {"description": "", "quantity": 1, "unit": "No.", "rate": 0},
             NotingSection: {"title": "", "items": []},
             LabourRow: {"description": "Labour charges", "labourers": 1, "days": 0, "rate": 0},
             VoucherGroup: {"description": "", "entries": []},
             VoucherEntry: {"date": "", "cm_no": "-", "firm": "", "amount": 0}}[model]
    try:
        return model.model_validate({**blank, **(old or {}), **obj}).model_dump()
    except ValueError as e:
        raise EditError("the new row is incomplete") from e


def _authority(text: str) -> str:
    t = text.strip().lower()
    for a in powers.load_book().authorities:
        if t in (a.id.lower(), a.title.lower()):
            return a.id
    if t in ("", "auto", "automatic"):
        return ""
    raise EditError(f"unknown authority {text}")


def apply_edits(kind: str, data: dict, edits: List[dict]):
    """-> (new data, problems). All paths refer to the document as it was before the edits."""
    new, problems = json.loads(json.dumps(data)), []
    lists = {}                              # list path -> structural edits
    for n, e in enumerate(edits):
        try:
            what, path = _allowed(kind, e["path"]), e["path"]
            if e["op"] == "append" or (what == "list" and e["op"].startswith("insert")):
                if what != "list":
                    path = path.rsplit(".", 1)[0]
                if isinstance(_find(data, path), list):
                    lists.setdefault(path, []).append((None, "append", n, _value(path, e["text"])))
                continue
            old = _find(data, path)
            parent, _, last = path.rpartition(".")
            if e["op"] == "replace":
                if what == "list":
                    raise EditError("a whole list can’t be replaced")
                if path == "clauses":
                    v = [c for c in re.split(r"[,\s]+(?:and\s+)?", e["text"].strip(' []"')) if c]
                    book = powers.load_book()
                    if any(not book.get(c.strip('"')) for c in v):
                        raise EditError(f"clause {e['text']} is not in the book")
                    v = [c.strip('"') for c in v]
                elif path == "authority":
                    v = _authority(e["text"])
                elif what == "row":
                    v = _value(parent, e["text"], old if isinstance(old, dict) else None)
                elif isinstance(old, (int, float)) and not isinstance(old, bool):
                    v = to_number(e["text"])
                else:
                    v = e["text"].strip()
                holder = _find(new, parent) if parent else new
                holder[int(last) if isinstance(holder, list) else last] = v
            elif what != "row":
                if e["op"] == "delete":
                    (_find(new, parent) if parent else new)[last] = 0 if isinstance(old, (int, float)) else (
                        [] if isinstance(old, list) else "")
                else:
                    raise EditError(f"nothing can be inserted at {path}")
            else:
                lists.setdefault(parent, []).append(
                    (int(last), e["op"], n, None if e["op"] == "delete" else _value(parent, e["text"])))
        except EditError as err:
            problems.append(str(err))
    # inner lists first, then from the end of each list, so that earlier positions stay valid
    rank = {"append": 0, "insert_after": 1, "delete": 2, "insert_before": 3}
    for path in sorted(lists, key=lambda p: -p.count(".")):
        target = _find(new, path)
        ops = lists[path]
        ends = [v for i, op, n, v in ops if op == "append"]
        size = len(target)
        for i, op, n, v in sorted((o for o in ops if o[1] != "append"),
                                  key=lambda o: (-o[0], rank[o[1]], -o[2])):
            if op == "delete":
                if i < size:
                    del target[i]
            else:
                target.insert(i + (op == "insert_after"), v)
        target.extend(ends)
    return DOC_TYPES[kind][1].model_validate(new).model_dump(), problems


# ------------------------------------------------------------------ telling the user what changed
def place(kind: str, data: dict, path: str) -> str:
    """'paragraphs_after.0' -> 'Point 3', in words the user sees on the page."""
    p = path.split(".")
    if p[0] in ("paragraphs_before", "paragraphs_after"):
        if len(p) == 1:
            return "Points " + ("before the table" if p[0] == "paragraphs_before" else "after the table")
        return f"Point {int(p[1]) + 1 + (len(data['paragraphs_before']) if p[0] == 'paragraphs_after' else 0)}"
    if p[0] == "sections" and len(p) > 1:
        sec = f"section {chr(65 + int(p[1]) % 26)}" if len(data["sections"]) > 1 else "the table"
        return f"Item {int(p[3]) + 1} in {sec}" if len(p) > 3 else f"Heading of {sec}" if p[-1] == "title" else \
            sec.capitalize()
    if p[0] == "groups" and len(p) > 1:
        return f"Approval {int(p[1]) + 1}" + (f", bill {int(p[3]) + 1}" if len(p) > 3 else "")
    if p[0] == "rows" and len(p) > 1:
        return f"Row {int(p[1]) + 1}"
    return {"subject": "Subject", "table_intro": "Line above the table", "lump_sum": "Amount", "clauses": "Clause",
            "authority": "Approving authority", "work_text": "Work", "purpose": "Purpose"}.get(
        p[0], p[0].replace("_", " ").capitalize())


def _show(v) -> str:
    if isinstance(v, dict):
        skip = {"items", "entries", "register_id", "clause"}
        return ", ".join(str(int(x) if isinstance(x, float) and x == int(x) else x)
                         for k, x in v.items() if k not in skip and x not in ("", None))
    if isinstance(v, list):
        return ", ".join(map(str, v))
    return str(int(v) if isinstance(v, float) and v == int(v) else v)


def describe(kind: str, data: dict, edits: List[dict]) -> List[dict]:
    """Edits with a readable place and the text before; edits that don't fit the document are dropped."""
    out = []
    for e in edits:
        _, bad = apply_edits(kind, data, [e])
        if bad:
            continue
        old = _find(data, e["path"])
        adds = e["op"] in ("append", "insert_before", "insert_after")
        before = "" if adds else _show(old)
        after = ""
        if e["op"] == "replace":
            after = _show(_find(apply_edits(kind, data, [e])[0], e["path"]))
        elif adds:
            lp = e["path"] if isinstance(old, list) else e["path"].rsplit(".", 1)[0]
            after = _show(_value(lp, e["text"]))
        if before == after:
            continue
        label = place(kind, data, e["path"])
        if adds:
            where = {"insert_before": "before", "insert_after": "after"}.get(e["op"], "at the end of")
            label = f"New, {where} {label[0].lower()}{label[1:]}"
        out.append({**e, "place": label, "before": before, "after": after})
    return out


def _numbers(text: str) -> set:
    return {f"{float(x.replace(',', '')):g}" if len(x) < 7 else x.replace(",", "").removesuffix(".0") for x in re.findall(r"\d+(?:,\d{2,3})*(?:\.\d+)?", text)}


def new_figures(kind: str, old: dict, new: dict, said: str) -> List[str]:
    """Figures in the new document that are neither in the old one nor in what the user said."""
    m = DOC_TYPES[kind][1]
    known = _numbers(outline(kind, old)) | _numbers(said) | _numbers(
        f"{m.model_validate(old).total:.0f} {m.model_validate(new).total:.0f}")
    known |= {str(i) for i in range(0, 11)}
    return sorted(_numbers(outline(kind, new)) - known, key=float)


# ================================================================== jobs
def _similar(data: dict, n: int = 2) -> str:
    """The office's own saved notings that are closest to this case: the AI follows their style."""
    def words(s):
        return {w for w in re.findall(r"[a-z]{4,}", s.lower())} - {"approval", "hesco", "hyderabad", "power", "wing", "colony"}
    want = words(json.dumps([data.get("subject", ""), data.get("paragraphs_before", [])]))
    approved = {e["id"] for e in powers.load_register() if e.get("approved")}
    ranked = []
    for d in library.list_docs("noting"):
        if d.data["subject"] == data.get("subject"):
            continue
        score = len(want & words(d.title)) + (2 if d.data["register_id"] in approved else 0)
        if score:
            ranked.append((score, d))
    ranked.sort(key=lambda x: -x[0])
    docs = [d.data for _, d in ranked[:n]]
    return "\n\n".join(json.dumps({k: d[k] for k in ("subject", "paragraphs_before", "paragraphs_after")},
                                  ensure_ascii=False, indent=1) for d in docs)


def write_noting(data: dict, notes: str):
    """Turn a rough reading into a finished noting. The table's figures are never touched. -> (data, missing)."""
    book = powers.load_book()
    items = [i["description"] for s in data["sections"] for i in s["items"]]
    prompt = ("Write the finished noting for this case.\n\nWHAT THE USER GAVE (page read word for word, and / or their "
              f"description, possibly in Urdu, Sindhi or Roman Urdu):\n{notes or '(only the rough reading below)'}\n\n"
              f"ROUGH READING OF IT:\n{outline('noting', data)}\n\n{_context('noting', data)}\n\n"
              f"ITEMS IN THE TABLE, in order: {json.dumps(items, ensure_ascii=False)}\n\n"
              "CLAUSES of the Book of Financial Powers (choose what fits the work; keep the ones already chosen unless "
              "clearly wrong):\n" + "\n".join(f"- {c.clause}: {c.nature}" for c in book.clauses))
    if style := _similar(data):
        prompt += f"\n\nEARLIER NOTINGS OF THIS OFFICE, for style only, never for facts:\n{style}"
    d = llm.ask("write", prompt, Draft, system=_system("noting"))
    new = json.loads(json.dumps(data))
    new.update(subject=d.subject.strip() or data["subject"],
               clauses=[c for c in d.clauses if book.get(c)] or data["clauses"],
               paragraphs_before=[p for p in d.paragraphs_before if p.strip()] or data["paragraphs_before"],
               paragraphs_after=[p for p in d.paragraphs_after if p.strip()] or data["paragraphs_after"])
    if len(d.item_names) == len(items):
        names = iter(d.item_names)
        for s in new["sections"]:
            for i in s["items"]:
                name = next(names).strip()
                if name and _numbers(name) == _numbers(i["description"]):   # "1/2 inch" must stay 1/2 inch
                    i["description"] = name
    missing = list(d.missing)
    odd = new_figures("noting", data, new, notes)
    if odd:
        missing.append(f"Check these figures in the text, they were not in your notes: {', '.join(odd)}")
    return DOC_TYPES["noting"][1].model_validate(new).model_dump(), missing


EDIT_RULES = """
Answer with edits to the document below. Rules:
- Use the paths exactly as listed; all paths refer to the document as it is now. "append" takes the path of a list.
- Change only what the instruction needs, but do carry it out fully: if a change makes another place wrong (a point that
  now repeats, a subject that no longer matches), edit that place too.
- To move something, delete it and insert it at the new place. One new point = one insert with the whole paragraph.
- A table row is a JSON object with the same fields as the other rows. Never put totals in rows or text.
- If the instruction is a question, answer it in "reply" and return no edits. If it cannot be done truthfully, do the
  part that can be, use […] for the missing fact, and say so in "reply".
"""


def assist(kind: str, data: dict, instruction: str, history: List[dict] = (), focus: str = "", pages: int = 0):
    """Carry out an instruction. -> {reply, edits, data, warnings}"""
    talk = "\n".join(f"{'User' if h['who'] == 'user' else 'You'}: {h['text']}" for h in list(history)[-8:])
    prompt = EDIT_RULES + f"\nDOCUMENT ({kind}):\n{outline(kind, data)}\n\n{_context(kind, data)}\n"
    if pages:
        prompt += f"It now prints on {pages} page(s).\n"
    if talk:
        prompt += f"\nCONVERSATION SO FAR:\n{talk}\n"
    if focus:
        try:
            _allowed(kind, focus)
            prompt += f"\nThe user has selected this place, and means it by \"this\": {focus} = {_show(_find(data, focus))}\n"
        except EditError:
            pass
    prompt += f"\nINSTRUCTION (may be in Urdu, Sindhi or Roman Urdu; the document stays in English):\n{instruction}"
    a = llm.ask("write", prompt, Assist, system=_system(kind))
    said = instruction + " " + " ".join(h["text"] for h in history)
    return _proposal(kind, data, [e.model_dump() for e in a.edits], a.reply, said)


def _proposal(kind, data, raw, reply, said):
    edits = describe(kind, data, raw)
    new, problems = apply_edits(kind, data, edits)
    warnings = []
    if len(edits) < len(raw):
        warnings.append("Part of the answer did not fit the document and was left out.")
    odd = new_figures(kind, data, new, said)
    if odd:
        warnings.append(f"Please check: the figure{'s' if len(odd) > 1 else ''} {', '.join(odd)} "
                        "did not come from you or the document.")
    return {"reply": reply, "edits": edits, "base": data, "data": new, "warnings": warnings + problems}


def review(kind: str, data: dict, pages: int = 0) -> dict:
    """Read the document as the approving officer and as an auditor would. -> {verdict, findings}"""
    prompt = (EDIT_RULES + f"\nDOCUMENT ({kind}):\n{outline(kind, data)}\n\n{_context(kind, data)}\n"
              + (f"It prints on {pages} page(s).\n" if pages else "")
              + "\nTASK: review this document before it is signed. Read it once as the approving officer and once as an "
                "auditor two years later. Find what matters: missing necessity or basis of rates, facts that "
                "contradict each other, items in the table that the text does not explain (or the other way round), a "
                "subject that does not match the work, the wrong clause for this kind of work, weak or informal "
                "wording, repetition, unclear request, poor order of the points.\n"
                "Give at most 7 findings, most important first; none if it is good. Do not report matters of taste, "
                "and do not repeat the same problem. Each finding has its own edits that work without the others; two "
                "findings must not edit the same place. Say it in simple words, for someone who is not a writer.")
    r = llm.ask("write", prompt, Review, system=_system(kind))
    found, taken = [], set()
    for f in r.findings:
        edits = describe(kind, data, [e.model_dump() for e in f.edits])
        if any(e["path"] in taken and e["op"] in ("replace", "delete") for e in edits):
            continue
        taken |= {e["path"] for e in edits if e["op"] in ("replace", "delete")}
        found.append({"title": f.title, "why": f.why, "importance": f.importance, "edits": edits})
    return {"verdict": r.verdict, "findings": found}


def _length(data: dict) -> int:
    return sum(len(p) for p in data["paragraphs_before"] + data["paragraphs_after"])


def _to_cut(points: float) -> int:
    """Characters to take out of the paragraphs to win this much height: about 78 on a 14 pt line, and a
    paragraph only gets shorter by whole lines."""
    return 78 * math.ceil(points / 14 + 1.5)


def fit_one_page(data: dict, count=None) -> dict:
    """Shorten the wording until the noting prints on one page; close up the table only if that is not enough.
    count(data) -> (pages, points of height too much). -> {reply, edits, data, warnings, pages}"""
    from .models import Noting
    from .noting import page_count
    count = count or (lambda d: page_count(Noting.model_validate(d)))
    pages, over = count(data)
    if pages == 1:
        return {"reply": "It already fits on one page.", "edits": [], "base": data, "data": data, "warnings": [], "pages": 1}
    size, base = _length(data), data
    tight = {**data, "compact": True}
    p2, over2 = count(tight)
    if p2 == 1:
        return {"reply": "It fits on one page now. The wording is unchanged; only the table rows and the bottom margin "
                         "are a little tighter.", "edits": [], "base": tight, "data": tight, "warnings": [], "pages": 1}
    cut = _to_cut(over)
    if cut > 0.25 * size:                   # too much for wording alone
        base, cut = tight, _to_cut(over2)
    best, tried = None, ""
    target = size - cut
    for _ in range(3):
        if target < 0.3 * size:             # shorter than this and the case is no longer explained
            break
        prompt = (EDIT_RULES + f"\nDOCUMENT (noting):\n{outline('noting', base)}\n\n{_context('noting', base)}\n\n"
                  f"INSTRUCTION: the noting must fit on one page. Shorten the paragraphs from {size} characters in "
                  f"total to at most {int(target)}. Merge points that belong together, cut repetition and filler, and "
                  "shorten the subject if it is long. Keep every fact that the approval or an auditor needs: who "
                  "reported, what was found, necessity, cost, clause, authority, request. Do not touch the table. "
                  "Never end with a point that is only half said." + tried)
        a = llm.ask("write", prompt, Assist, system=_system("noting"))
        got = _proposal("noting", base, [e.model_dump() for e in a.edits], a.reply, "")
        n, left = count(got["data"])
        best = {**got, "pages": n}
        if n == 1:
            return best
        tried = (f"\nYour last attempt came to {_length(got['data'])} characters and was still too long for the page. "
                 "Be stricter this time.")
        target = min(target, _length(got["data"])) - _to_cut(left)
        if base is not tight:               # its own closing-up counts from now on
            base, target = tight, target + _to_cut(over) - _to_cut(over2)
    if best:
        best["reply"] = (f"I shortened it as far as is safe, but it still prints on {best['pages']} pages, because the "
                         "table and the signatures need most of the first page.")
        return best
    return {"reply": "This noting can’t fit on one page: the table and the space for the signatures leave too "
                     "little room for the text. I made the rows tighter. You could move some items to a separate noting.",
            "edits": [], "base": tight, "data": tight, "warnings": [], "pages": p2}

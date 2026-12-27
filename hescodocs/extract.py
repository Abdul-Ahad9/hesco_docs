"""Photos of handwritten pages / bills -> structured data, using the Gemini API (free tier).

Gemini only reads and drafts. It never decides totals: amounts are recomputed
by the generators from quantity x rate.
"""
from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path
from typing import List, Tuple, Type

from pydantic import BaseModel, Field, create_model

from .models import HandReceipt, LabourReceipt, Noting
from .powers import load_book

EXAMPLES = Path(__file__).resolve().parent.parent / "examples"
DEFAULT_MODEL = os.environ.get("GEMINI_MODEL", "gemini-flash-latest")

COMMON = """
You are helping a Civil Supervisor at HESCO (Hyderabad Electric Supply Company, WAPDA),
Pakistan, prepare official documents from photos of handwritten pages, cash memos and bills.

General rules:
- Read every photo carefully. Handwriting may be rough, with crossed-out words: ignore struck-out text.
- Numbers: return plain numbers (1654, not "1,654/-"). Never compute or invent totals.
- Fix spelling and grammar, expand obvious abbreviations (Hyd. may stay as "Hyd." in addresses).
- Keep proper nouns (names, places, shops, flat numbers) exactly as written.
- Do NOT invent facts that are not on the page. If something needed is unreadable or missing,
  put your best reading in the field and add a short note to "warnings"
  (e.g. "Rate of item 3 unclear, read as 780").
- You may use **bold** markers around words that should be bold.
- The upload may also be an OLD TYPED DOCUMENT (scan, PDF or Word file) that has to be re-made. Then take over
  all its facts, items, names and figures exactly, and only correct the language.
"""

NOTING_GUIDE = """
Task: write a formal HESCO NOTING SHEET from the handwritten draft.

LANGUAGE (this is an official file of a Pakistani public-sector company; it must read like one):
- Formal, impersonal official English as used in Government of Pakistan / WAPDA office notings.
  Third person only: the writer is "the undersigned"; never "I", "we", "our", "you".
- Use established noting phrases where they fit, e.g.:
  "It is submitted that ...", "It is pertinent to mention that ...", "In this regard, ...",
  "Accordingly, ...", "on the request of", "in compliance with the directions of the competent authority",
  "a physical inspection was carried out", "on the basis of actual site requirements",
  "as per prevailing local market rates", "in order to avoid any inconvenience to the residents",
  "to accord approval", "approval is solicited", "on most urgent basis" (only if the page says it is urgent).
- Prefer precise, measured statements: "has become unserviceable", "requires immediate repair",
  "is in a dilapidated condition" instead of informal words like "broken", "bad", "not working".
- Complete sentences, no contractions, no slang, no exclamation marks, no rhetorical or flowery language.
  Do not exaggerate and do not add facts, reasons or urgency that the page does not give.
- A senior officer must be able to decide from the noting alone: say what is needed, where, why, what it costs,
  under which power it can be approved, and exactly what approval is sought -- in that order.
- Prefer the short word and the active fact: "for" not "for the purpose of", "to" not "in order to" when it
  reads well, "because of" not "due to the reason that". Never pad a short case with general statements.
- Name the thing and place in full once, then refer to it briefly ("the pump", "the said flat").
- One idea per paragraph, normally 2 to 4 sentences. Do not repeat the same point in two paragraphs.
- Check every sentence before returning it: subject-verb agreement, articles (a / an / the), consistent
  tense (past tense for what was done: "an inspection was carried out", present perfect for the
  condition found: "the motor has become unserviceable", "the street lights have been damaged").
  Split long run-on sentences. "expenditure" is singular. "comprise" takes no "of". Avoid "the same" as a pronoun and needless words such as "duly",
  "accordingly" twice, or "the undersigned" in every sentence.
- Write numbers of items as "02 Nos.", "01 No." in the text, matching the table.
- Dates as dd.mm.yyyy. Designations with capitals: Executive Engineer, Sub-Divisional Officer, Pump Operator.
- Item descriptions in Title Case with standard trade names: "G.I. Pipe 1/2\\"", "Bib Cock (C.P.)",
  "Wash Hand Basin with Accessories", "Labour Charges".

STRUCTURE:
- subject: UPPER CASE, starts with "APPROVAL FOR ...", states the work and ends with the location,
  e.g. "APPROVAL FOR REPAIR OF WATER SUPPLY PUMP AT MAIN OVERHEAD TANK, POWER WING COLONY, HESCO HYDERABAD".
- paragraphs_before (background):
  1. "It is submitted that ..." -- who reported or requested what, where (with reference if any).
  2. "Accordingly, ..." -- the site inspection and what was found, and why the work is necessary.
  Do not end the last paragraph with "as under:"; the line above the table (table_intro) already says it.
- sections: only if the page lists items with quantities/rates. Group items by building/location
  if the page does (each group = one section with a title like "Repair and Maintenance of Flat No. B-11").
  One block with no heading -> one section with title "".
- lump_sum: if the page only gives one total amount (no item list), put it here and leave sections empty.
- paragraphs_after, in this order:
  1. total: "The total cost of the above-mentioned works is estimated at {AMOUNT}."
     (the generator writes the amount and the amount in words).
  2. competency, with tokens exactly like this:
     "As per the **Book of Financial Powers of Distribution Companies**, vide **Clause {CLAUSE}**,
     the **{AUTHORITY}** is competent to accord approval for {NATURE} within the delegated financial powers."
     Keep "Clause {CLAUSE}" and "accord approval for {NATURE}" word for word, even with several clauses:
     the app turns them into "Clauses 6.2 and 10.20" and "accord administrative approval of ..." itself.
  3. request: "In view of the above, the case is submitted for kind approval of the **{AUTHORITY}**
     for <the work and location> at an estimated cost of {AMOUNT_SHORT}, please."
  4. only if the page mentions hand receipt payment: "**Payment against the said expenditure may be
     claimed through Hand Receipt.**"
  Never write a clause number or an authority name in the text: always use {CLAUSE} and {AUTHORITY}.
  The app fills them in and picks the lowest authority competent for the total.
- clauses: the clause number(s) from the CLAUSE LIST below whose nature best fits the work, normally one.
  If the page writes clause numbers, use those. If nothing fits, use [] and add a warning.
  Use more than one only when the page says so or the work plainly has parts of different natures,
  e.g. local purchase of stores (6.2) plus labour / repair charges (10.20 or 3.2.1). Then give each
  item the "clause" it falls under; leave an item's clause "" if it falls under every clause cited.
  With a single clause, leave every item's clause "".
  Leave "authority" and "register_id" empty.
- Do not write the signature block (Supervisor / SDO / XEN); the template already has it.
"""

LABOUR_GUIDE = """
Task: fill a LABOUR PAYMENT HAND RECEIPT (a labourer acknowledges receiving labour charges).
- receiver_name / father_name: the labourer (contractor) and his father. Keep spelling as written.
- work_text: phrase that follows "against the labour charges for", e.g.
  "carrying out excavation, dewatering and refilling work at Main Kotri–Hyderabad Road".
- rows: one row per line of labour: number of labourers, number of days, rate per labourer per day.
  Description says what that line is for: "Excavation of trench", "Labour charges (with tools)".
  Different rates, trades (mason / helper) or dates always go in separate rows.
- unit: "Labourer" unless the page names a trade ("Mason", "Plumber", "Helper", ...). When work is paid by the
  job or by measurement, use unit "Job", "Rft", "Cft", "Trip" etc., put the quantity in labourers, and days = 0.
- period: the dates worked in that row, only if written on the page.
- table: always "auto".
- payer_text / payer_signature_name: keep the defaults unless the page names a different payer.
"""

VOUCHER_GUIDE = """
Task: fill the HESCO HAND RECEIPT voucher that claims several bills together.
- groups: one group per approval/noting, NOT per bill. One approval usually covers bills from SEVERAL firms
  (e.g. sanitary shop + building material shop + hiring of labour): put all of them in the entries of that
  one group. Never repeat the same approval as two groups. description = the approval text,
  e.g. "Approval for purchase of elect. items to attend official complaints in Power Wing Colony".
- entries: one per bill / cash memo / labour hand receipt under that approval:
  date as dd.mm.yy, cm_no = cash memo number or "-", firm = shop name and address
  (e.g. "Wali Sanitary, Saddar Hyd."), amount = the bill total.
  For labour: firm = "Payment Hand Receipt of Hiring Labour *(N.I.C. copy attached)*".
- Leave voucher_no / dated empty unless written. Keep the other defaults unless the page says otherwise.
"""

KINDS = {
    "noting": (Noting, NOTING_GUIDE, ["noting_29670.json", "noting_pump_16500.json"]),
    "labour": (LabourReceipt, LABOUR_GUIDE, ["labour_24810.json"]),
    "voucher": (HandReceipt, VOUCHER_GUIDE, ["voucher_103480.json"]),
}


def _wrapper(model: Type[BaseModel]) -> Type[BaseModel]:
    return create_model(
        f"{model.__name__}Extraction",
        data=(model, ...),
        warnings=(List[str], Field(description="Things you could not read clearly or had to guess")),
    )


def build_prompt(kind: str, extra_instructions: str = "") -> str:
    model, guide, example_files = KINDS[kind]
    examples = []
    for f in example_files:
        p = EXAMPLES / f
        if p.exists():
            examples.append(f"Example of a finished document's data ({f}):\n{p.read_text(encoding='utf-8')}")
    prompt = COMMON + guide
    if kind == "noting":
        book = load_book()
        prompt += "\nCLAUSE LIST (Book of Financial Powers):\n" + "\n".join(
            f"- {c.clause}: {c.nature}" for c in book.clauses) + "\n"
    prompt += "\n\n" + "\n\n".join(examples)
    if extra_instructions.strip():
        prompt += f"\n\nExtra instructions from the user (follow these):\n{extra_instructions.strip()}"
    prompt += ('\n\nNow read the attached photo(s) and return JSON: {"data": {...}, "warnings": [...]}')
    return prompt


class _Texts(BaseModel):
    texts: List[str]


def _generate(contents, schema: Type[BaseModel], api_key: str | None, model_name: str | None):
    """One Gemini call returning JSON. Retries when Google is busy, and without the schema for
    models that reject complex schemas."""
    from google import genai
    from google.genai import types

    api_key = api_key or os.environ.get("GEMINI_API_KEY")
    if not api_key:
        raise RuntimeError("No Gemini API key. Add it on the Settings page or put GEMINI_API_KEY=... in .env.")
    client = genai.Client(api_key=api_key)
    contents = [types.Part.from_bytes(data=c[0], mime_type=c[1]) if isinstance(c, tuple) else c for c in contents]
    use_schema = True
    for attempt in range(4):
        config = types.GenerateContentConfig(response_mime_type="application/json", temperature=0.2,
                                             response_schema=schema if use_schema else None)
        try:
            resp = client.models.generate_content(model=model_name or DEFAULT_MODEL, contents=contents,
                                                  config=config)
            if not resp.text:
                raise RuntimeError("Gemini returned an empty answer. Try again, or use a clearer photo.")
            return schema.model_validate(json.loads(resp.text))
        except Exception as e:
            code = getattr(e, "code", None)
            if use_schema and "schema" in str(e).lower():
                use_schema = False
            elif code in (429, 500, 503) and attempt < 3:
                time.sleep(2 * 2 ** attempt)
            elif code == 429:
                raise RuntimeError("The free Gemini limit is used up for now. Wait a minute (or until tomorrow), "
                                   "or choose another model on the Settings page.") from e
            else:
                raise
    raise RuntimeError("Gemini did not answer. Please try again.")


# ---------------------------------------------------------------- improve wording
POLISH = """
You edit official English for the office file of HESCO, a Pakistani public-sector company.
Improve the wording of each text below: correct grammar, spelling, articles and tense; make it formal, precise,
impersonal and concise, as in a well-written Government of Pakistan office noting.
Strict rules:
- Do NOT add, remove or change any fact, name, place, number, amount, date, clause, quantity or unit.
- Keep every token in curly braces, e.g. {AMOUNT} or {AUTHORITY}, exactly once where it belongs, and keep
  the phrases "Clause {CLAUSE}" and "accord approval for {NATURE}" word for word. Keep **bold** markers.
- Never "I", "we", "you", "our". No contractions, no flowery language, no exaggeration.
- Keep a text in UPPER CASE if it is in UPPER CASE. If a text is already good, return it unchanged.
- Return JSON {"texts": [...]} with exactly the same number of texts, in the same order.
"""


def facts(text: str):
    """Everything in a text that rewording must not change: numbers and {TOKENS}."""
    return sorted(re.findall(r"\{[A-Z_]+\}|\d+(?:[.,]\d+)*", text or ""))


def polish(texts: List[str], api_key: str | None = None, model_name: str | None = None,
           extra_instructions: str = "", ask=None):
    """Improve the wording of several texts. -> (new texts, notes). A rewrite that changes a number,
    amount or {TOKEN} is thrown away and the original kept."""
    prompt = POLISH
    if extra_instructions.strip():
        prompt += f"\nExtra instructions from the user:\n{extra_instructions.strip()}\n"
    prompt += "\nTexts:\n" + json.dumps({"texts": texts}, ensure_ascii=False, indent=1)
    new = (ask or _generate)([prompt], _Texts, api_key, model_name).texts
    if len(new) != len(texts):
        raise RuntimeError("Gemini returned a different number of paragraphs, so nothing was changed. Try again.")
    out, notes = [], []
    for old, n in zip(texts, new):
        n = " ".join(n.split())
        if not n or facts(old) != facts(n):
            out.append(old)
            if n != old:
                notes.append(f"Kept your wording of “{old[:60]}…”: the rewrite changed a figure.")
        else:
            out.append(n)
    return out, notes


def extract(kind: str, images: List[Tuple[bytes, str]], api_key: str | None = None,
            model_name: str | None = None, extra_instructions: str = ""):
    """images: list of (bytes, mime_type). Returns (data_model_instance, warnings)."""
    wrapper = _wrapper(KINDS[kind][0])
    parsed = _generate([*images, build_prompt(kind, extra_instructions)], wrapper, api_key, model_name)
    data, warnings = parsed.data, list(parsed.warnings)
    if kind == "noting":
        data.authority, data.register_id = "", ""
        book = load_book()
        for c in data.clause_list:
            if not book.get(c):
                warnings.append(f"Gemini suggested clause '{c}', which is not in financial_powers.json")
    elif kind == "labour":
        data.table = "auto"
    else:
        for g in data.groups:
            g.register_id = ""
        data = data.merged()
    return data, warnings


def list_models(api_key: str | None = None) -> List[str]:
    """Gemini models available to this key that can read images (for the settings dropdown)."""
    from google import genai
    client = genai.Client(api_key=api_key or os.environ.get("GEMINI_API_KEY"))
    names = []
    for m in client.models.list():
        actions = getattr(m, "supported_actions", None) or []
        name = m.name.replace("models/", "")
        if "generateContent" in actions and "gemini" in name and not any(
                x in name for x in ("tts", "image", "embedding", "audio", "live")):
            names.append(name)
    return sorted(names)

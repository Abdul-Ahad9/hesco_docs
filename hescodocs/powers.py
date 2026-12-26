"""Book of Financial Powers: who may approve how much, under which clause,
plus a register of notings so yearly clause budgets can be tracked.

Data lives in financial_powers.json (edit by hand). The register lives in
output/register.json and is changed from the app (mark approved / unmark / delete).
"""
from __future__ import annotations

import datetime as dt
import json
import re
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional

from .money import to_number

ROOT = Path(__file__).resolve().parent.parent
POWERS_FILE = ROOT / "financial_powers.json"
REGISTER_FILE = ROOT / "output" / "register.json"

FULL = float("inf")
BLANK = "____"


# ---------------------------------------------------------------- book data
@dataclass
class Authority:
    id: str
    title: str
    book_level: str = ""


@dataclass
class Clause:
    clause: str
    nature: str
    limits: Dict[str, float]          # authority id -> per-case limit (inf = full powers)
    yearly_budget: Optional[float]    # None = no yearly limit (whole office)
    note: str = ""
    yearly_limits: Dict[str, float] = field(default_factory=dict)  # authority id -> max per year

    def limit_text(self, auth_id: str) -> str:
        lim = self.limits.get(auth_id)
        if lim is None:
            return "—"
        text = "Full Powers" if lim == FULL else f"Rs. {lim:,.0f}"
        if auth_id in self.yearly_limits:
            text += f" (max Rs. {self.yearly_limits[auth_id]:,.0f}/year)"
        return text


@dataclass
class Book:
    authorities: List[Authority]      # lowest first
    clauses: List[Clause]

    def auth(self, auth_id: str) -> Optional[Authority]:
        return next((a for a in self.authorities if a.id == auth_id), None)

    def get(self, clause_no: str) -> Optional[Clause]:
        key = (clause_no or "").strip()
        return next((c for c in self.clauses if c.clause == key), None)

    def competent(self, clause_no: str, amount: float, exclude_id: str = "") -> Optional[Authority]:
        """Lowest authority whose per-case limit covers the amount and whose yearly limit
        (if the book sets one) still has room this financial year."""
        if not self.get(clause_no):
            return None
        return next((a for a in self.authorities
                     if self.can_approve(clause_no, a.id, amount, exclude_id)), None)

    def can_approve(self, clause_no: str, auth_id: str, amount: float, exclude_id: str = "") -> bool:
        c = self.get(clause_no)
        lim = c.limits.get(auth_id) if c else None
        if lim is None or amount > lim:
            return False
        left = yearly_left(c, auth_id, exclude_id)
        return left is None or amount <= left


    def competent_all(self, parts, exclude_id: str = "") -> Optional[Authority]:
        """Lowest authority that is at least as high as the one each clause needs for its share:
        the highest of the per-clause lowest competent authorities. None if any clause has none."""
        found = [self.competent(c, a, exclude_id) for c, a in parts]
        if not found or None in found:
            return None
        return max(found, key=self.authorities.index)

    def can_approve_all(self, parts, auth_id: str, exclude_id: str = "") -> bool:
        return bool(parts) and all(self.can_approve(c, auth_id, a, exclude_id) for c, a in parts)


def yearly_left(clause: Clause, auth_id: str, exclude_id: str = "") -> Optional[float]:
    """Room left this financial year in the authority's own yearly limit, or None if no limit."""
    cap = clause.yearly_limits.get(auth_id)
    if cap is None:
        return None
    return cap - used_budget(clause.clause, exclude_id=exclude_id, authority=auth_id)


def _limit(v) -> float:
    if isinstance(v, str) and v.strip().lower() in ("full", "full powers"):
        return FULL
    return to_number(v)


def load_book(path: Path = POWERS_FILE) -> Book:
    if not path.exists():
        return Book([], [])
    raw = json.loads(path.read_text(encoding="utf-8"))
    auths = [Authority(a["id"], a["title"], a.get("book_level", "")) for a in raw.get("authorities", [])]
    clauses = []
    for c in raw.get("clauses", []):
        yb = c.get("yearly_budget")
        clauses.append(Clause(
            clause=str(c["clause"]).strip(),
            nature=c.get("nature", ""),
            limits={k: _limit(v) for k, v in (c.get("limits") or {}).items() if v not in (None, "")},
            yearly_budget=None if yb in (None, "", "unlimited") else to_number(yb),
            note=c.get("note", ""),
            yearly_limits={k: to_number(v) for k, v in (c.get("yearly_limits") or {}).items()
                           if v not in (None, "")},
        ))
    return Book(auths, clauses)


def approver(book: Book, parts, authority_id: str = "", exclude_id: str = "") -> Optional[Authority]:
    """The chosen authority, or ('' = auto) the lowest one competent under every clause."""
    return book.auth(authority_id) if authority_id else book.competent_all(parts, exclude_id)


def signature_chain(book: Book, parts, authority_id: str = "", exclude_id: str = "") -> Optional[List[str]]:
    """Titles that sign after the Supervisor: every authority from the lowest up to the approving one.
    None when the approving authority can't be worked out (the template's default block is kept)."""
    a = approver(book, parts, authority_id, exclude_id)
    if a is None:
        return None
    return [x.title for x in book.authorities[:book.authorities.index(a) + 1]]


def join_words(items: List[str]) -> str:
    """['a'] -> 'a';  ['a', 'b'] -> 'a and b';  ['a', 'b', 'c'] -> 'a, b and c'."""
    items = [i for i in items if i]
    if len(items) < 2:
        return "".join(items)
    return ", ".join(items[:-1]) + " and " + items[-1]


def _nature(c: Optional[Clause]) -> str:
    n = (c.nature if c else "").strip().rstrip(".")
    if not n:
        return BLANK
    return n if n[:2].isupper() else n[0].lower() + n[1:]   # keep acronyms like 'IT ...'


_SANCTION = re.compile(r"^(administrative approval|technical sanction)(?: to estimates)? (?:of|for|to) (.+)$")


def _sanction(nature: str):
    """'administrative approval of X' -> ('administrative approval', 'X'); other natures -> None."""
    m = _SANCTION.match(nature)
    return (m.group(1), m.group(2)) if m else None


def resolve(book: Book, parts, authority_id: str = "", exclude_id: str = "", total: float | None = None):
    """-> dict of texts for the noting tokens. authority_id '' means 'lowest competent'.
    Unknown parts become '____'.
      clause:  '10.20' or '6.2 and 10.20'
      nature:  the clause natures, joined (each with its share when the amount is split between them)
      accord:  what follows 'competent to accord': 'approval for local purchase of ...',
               'administrative approval of ordinary repairs of buildings',
               'administrative approval and technical sanction of ...' (same work under two clauses)
      authority, many (more than one clause)"""
    from .money import fmt
    a = approver(book, parts, authority_id, exclude_id)
    split = len(parts) > 1 and total is not None and any(abs(amt - total) > 0.5 for _, amt in parts)
    natures = [_nature(book.get(c)) for c, _ in parts]
    shares = [f", amounting to Rs. {fmt(amt)}" if split else "" for _, amt in parts]

    sanctions = [_sanction(n) for n in natures]
    if not split and len(parts) > 1 and all(sanctions) and len({s[1] for s in sanctions}) == 1:
        # administrative approval + technical sanction of the same work: name the work once
        kinds = list(dict.fromkeys(s[0] for s in sanctions))
        accord = nature = f"{join_words(kinds)} of {sanctions[0][1]}"
    else:
        nature = join_words([n + sh for n, sh in zip(natures, shares)])
        accords, said_approval = [], False
        for n, s_, sh in zip(natures, sanctions, shares):
            if s_ or n == BLANK:
                accords.append(n + sh)
            else:
                accords.append(("for " if said_approval else "approval for ") + n + sh)
                said_approval = True
        accord = join_words(accords)
    return {
        "clause": join_words([c for c, _ in parts]) or BLANK,
        "nature": nature or BLANK,
        "accord": accord or f"approval for {BLANK}",
        "authority": a.title if a else BLANK,
        "many": len(parts) > 1,
    }


# ---------------------------------------------------------------- financial year
def fiscal_year(d: dt.date | None = None) -> str:
    """1 July - 30 June. 2026-12-01 -> '2026-27'."""
    d = d or dt.date.today()
    start = d.year if d.month >= 7 else d.year - 1
    return f"{start}-{(start + 1) % 100:02d}"


def iso_date(text) -> Optional[dt.date]:
    """'2026-12-01' -> date; None for anything else (older registers may hold 'NaT')."""
    try:
        return dt.date.fromisoformat(str(text or "")[:10])
    except ValueError:
        return None


def fy_of(entry: dict) -> str:
    d = iso_date(entry.get("approved_on")) or iso_date(entry.get("created"))
    return fiscal_year(d) if d else ""


# ---------------------------------------------------------------- register
def load_register(path: Path = REGISTER_FILE) -> List[dict]:
    if not path.exists():
        return []
    return json.loads(path.read_text(encoding="utf-8"))


def save_register(entries: List[dict], path: Path = REGISTER_FILE) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(entries, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)


def parts_of(entry: dict) -> List[tuple]:
    """[(clause, amount)] of a register entry. Older entries hold one clause and the whole amount."""
    if entry.get("parts"):
        return [(p["clause"], to_number(p["amount"])) for p in entry["parts"]]
    return [(entry.get("clause", ""), to_number(entry.get("amount")))]


def record(register_id: str, *, parts, authority: str, amount: float, subject: str,
           file: str, path: Path = REGISTER_FILE) -> str:
    """Add a noting to the register, or update it if register_id already exists
    (re-generating the same noting must not count twice). parts = [(clause, amount)]. Returns the id."""
    entries = load_register(path)
    entry = next((e for e in entries if register_id and e["id"] == register_id), None)
    if entry is None:
        entry = {"id": register_id or uuid.uuid4().hex[:12], "created": dt.datetime.now().isoformat(timespec="seconds"),
                 "approved": False, "approved_on": None}
        entries.append(entry)
    entry.update(clause=", ".join(c for c, _ in parts), parts=[{"clause": c, "amount": a} for c, a in parts],
                 authority=authority, amount=amount, subject=subject, file=file)
    save_register(entries, path)
    return entry["id"]


def set_approved(entry_id: str, approved: bool, on: dt.date | None = None,
                 path: Path = REGISTER_FILE) -> None:
    entries = load_register(path)
    for e in entries:
        if e["id"] == entry_id:
            e["approved"] = approved
            e["approved_on"] = (on or dt.date.today()).isoformat() if approved else None
    save_register(entries, path)


def delete_entry(entry_id: str, path: Path = REGISTER_FILE) -> None:
    save_register([e for e in load_register(path) if e["id"] != entry_id], path)


def used_budget(clause_no: str, fy: str | None = None, exclude_id: str = "",
                path: Path = REGISTER_FILE, authority: str | None = None) -> float:
    """Sum of APPROVED notings' shares under this clause in the financial year
    (only those approved by `authority`, if given)."""
    fy = fy or fiscal_year()
    return sum(a for e in load_register(path)
               if e.get("approved") and fy_of(e) == fy and e["id"] != exclude_id
               and (authority is None or e.get("authority") == authority)
               for c, a in parts_of(e) if c == clause_no)

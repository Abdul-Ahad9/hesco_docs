"""Book of Financial Powers: who may approve how much, under which clause,
plus a register of notings so yearly clause budgets can be tracked.

Data lives in financial_powers.json (edit by hand). The register lives in
output/register.json and is changed from the app (mark approved / unmark / delete).
"""
from __future__ import annotations

import datetime as dt
import json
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


def signature_chain(book: Book, clause_no: str, authority_id: str, amount: float,
                    exclude_id: str = "") -> Optional[List[str]]:
    """Titles that sign after the Supervisor: every authority from the lowest up to the approving one.
    None when the approving authority can't be worked out (the template's default block is kept)."""
    a = book.auth(authority_id) if authority_id else book.competent(clause_no, amount, exclude_id)
    if a is None:
        return None
    ids = [x.id for x in book.authorities]
    return [x.title for x in book.authorities[:ids.index(a.id) + 1]]


def resolve(book: Book, clause_no: str, authority_id: str, amount: float, exclude_id: str = ""):
    """-> (clause_no, nature, authority_title) for filling the noting text.
    authority_id '' means 'lowest competent'. Unknown parts become '____'."""
    c = book.get(clause_no)
    a = book.auth(authority_id) if authority_id else book.competent(clause_no, amount, exclude_id)
    nature = c.nature if c else BLANK
    if nature and nature != BLANK and not nature[:2].isupper():
        nature = nature[0].lower() + nature[1:]
    return ((clause_no or "").strip() or BLANK, nature, a.title if a else BLANK)


# ---------------------------------------------------------------- financial year
def fiscal_year(d: dt.date | None = None) -> str:
    """1 July - 30 June. 2026-12-01 -> '2026-27'."""
    d = d or dt.date.today()
    start = d.year if d.month >= 7 else d.year - 1
    return f"{start}-{(start + 1) % 100:02d}"


def fy_of(entry: dict) -> str:
    when = entry.get("approved_on") or entry.get("created", "")[:10]
    try:
        return fiscal_year(dt.date.fromisoformat(when))
    except ValueError:
        return ""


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


def record(register_id: str, *, clause: str, authority: str, amount: float, subject: str,
           file: str, path: Path = REGISTER_FILE) -> str:
    """Add a noting to the register, or update it if register_id already exists
    (re-generating the same noting must not count twice). Returns the id."""
    entries = load_register(path)
    entry = next((e for e in entries if register_id and e["id"] == register_id), None)
    if entry is None:
        entry = {"id": register_id or uuid.uuid4().hex[:12], "created": dt.datetime.now().isoformat(timespec="seconds"),
                 "approved": False, "approved_on": None}
        entries.append(entry)
    entry.update(clause=clause, authority=authority, amount=amount, subject=subject, file=file)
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
    """Sum of APPROVED notings under this clause in the financial year
    (only those approved by `authority`, if given)."""
    fy = fy or fiscal_year()
    return sum(to_number(e.get("amount")) for e in load_register(path)
               if e.get("approved") and e.get("clause") == clause_no and fy_of(e) == fy
               and e["id"] != exclude_id and (authority is None or e.get("authority") == authority))

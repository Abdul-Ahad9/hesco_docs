"""Data for the three document types.

Gemini fills these from photos; you correct them on the review screen;
the generators turn them into DOCX. Amounts and totals are always
computed from quantity x rate, never taken from the AI.

Text fields may use **bold** and *italic* markers.
Noting paragraphs may use these tokens, which the generator fills in:
    {AMOUNT}        -> Rs. 29,670/- (Rupees Twenty-Nine Thousand Six Hundred Seventy Only)
    {AMOUNT_SHORT}  -> Rs. 29,670/- only
    {CLAUSE}        -> 10.20        (several clauses: "6.2 and 10.20", and "Clause" becomes "Clauses")
    {NATURE}        -> other contingent expenditure not covered under specific items (non-recurring)
    {AUTHORITY}     -> Executive Engineer (CWD)   (lowest competent for the amount under each clause,
                                                   or the one chosen)
A noting may cite several clauses. An item with its own clause counts only under that clause;
an item without one counts under every clause of the noting (e.g. administrative approval and
technical sanction of the same work).
"""
from __future__ import annotations

from typing import List

from pydantic import BaseModel, Field, model_validator

from .money import to_number


# ---------------------------------------------------------------- Noting sheet
class NotingItem(BaseModel):
    description: str = Field(description="Item name, e.g. 'G.I. Union'")
    quantity: float = Field(description="Number only, e.g. 2")
    unit: str = Field(description="Unit as written: 'No.', 'Set', 'Kg', 'Rft', 'Job', etc.")
    rate: float = Field(description="Rate in rupees, number only")
    clause: str = Field(
        default="",
        description="Only when the noting cites more than one clause and this item falls under one of "
                    "them: that clause number. Otherwise empty.")

    @property
    def amount(self) -> float:
        return to_number(self.quantity) * to_number(self.rate)


class NotingSection(BaseModel):
    title: str = Field(description="Section heading such as 'Repair and Maintenance of Flat No. B-11'. "
                                   "Empty string if the estimate has only one block with no heading.")
    items: List[NotingItem]

    @property
    def total(self) -> float:
        return sum(i.amount for i in self.items)


class Noting(BaseModel):
    subject: str = Field(description="Subject in UPPER CASE")
    clauses: List[str] = Field(
        default_factory=list,
        description="Clause numbers from the Book of Financial Powers list, e.g. ['10.20']. Usually one; "
                    "more only when the work clearly falls under more than one. Empty list if none fits.")
    authority: str = Field(
        default="",
        description="Leave empty: the app picks the lowest competent authority for the total.")
    register_id: str = Field(default="", description="Leave empty.")
    paragraphs_before: List[str] = Field(
        description="Numbered paragraphs that come before the estimate table")
    table_intro: str = Field(
        default="The estimated expenditure is as under:",
        description="Unnumbered bold line just above the table")
    sections: List[NotingSection] = Field(
        default_factory=list,
        description="Itemised estimate. Empty list if the page only gives a lump-sum amount.")
    lump_sum: float = Field(
        default=0,
        description="Total amount when there is NO itemised table; 0 otherwise")
    paragraphs_after: List[str] = Field(
        description="Numbered paragraphs after the table. Use {AMOUNT} / {AMOUNT_SHORT} tokens for the total.")

    @model_validator(mode="before")
    @classmethod
    def _old_single_clause(cls, v):
        """Notings saved before several clauses were allowed have "clause": "10.20"."""
        if isinstance(v, dict) and "clause" in v:
            v = dict(v)
            old = str(v.pop("clause") or "").strip()
            if old and not v.get("clauses"):
                v["clauses"] = [old]
        return v

    @property
    def total(self) -> float:
        if any(s.items for s in self.sections):
            return sum(s.total for s in self.sections)
        return to_number(self.lump_sum)

    @property
    def items(self) -> List[NotingItem]:
        return [i for s in self.sections for i in s.items]

    @property
    def clause_list(self) -> List[str]:
        """Chosen clauses, then any clause set only on an item, without repeats."""
        out = []
        for c in [*self.clauses, *(i.clause for i in self.items)]:
            c = (c or "").strip()
            if c and c not in out:
                out.append(c)
        return out

    def clause_parts(self) -> List[tuple]:
        """[(clause, amount under it)]. Items without a clause count under every clause."""
        if not self.items:
            return [(c, self.total) for c in self.clause_list]
        parts = [(c, sum(i.amount for i in self.items if (i.clause or "").strip() in ("", c)))
                 for c in self.clause_list]
        return [(c, a) for c, a in parts if a > 0] or parts   # a chosen clause no item falls under


# ------------------------------------------------- Labour payment hand receipt
class LabourRow(BaseModel):
    description: str = Field(description="e.g. 'Labour charges' or 'Labour charges (with tools)'")
    labourers: float = Field(description="Number of labourers")
    days: float = Field(description="Number of days")
    rate: float = Field(description="Rate per labourer per day, in rupees")

    @property
    def amount(self) -> float:
        return to_number(self.labourers) * to_number(self.days) * to_number(self.rate)


class LabourReceipt(BaseModel):
    date: str = Field(default="", description="Date if written, else empty string")
    receiver_name: str
    father_name: str
    cnic: str = Field(default="", description="CNIC if written, else empty string")
    payer_text: str = Field(
        default="Mr. Nazir Ahmed, Supervisor Civil, HESCO, Power Wing Colony, Hyderabad",
        description="Who paid, as it should appear in the body")
    work_text: str = Field(
        description="What the labour did and where, starting with a verb-ing phrase, e.g. "
                    "'carrying out excavation and refilling work at 132 KV Colony, Qasimabad'")
    rows: List[LabourRow]
    payer_signature_name: str = Field(default="Nazir Ahmed (Civil Supervisor)")

    @property
    def total(self) -> float:
        return sum(r.amount for r in self.rows)


# ------------------------------------------- HESCO hand receipt (voucher / FS)
class VoucherEntry(BaseModel):
    date: str = Field(description="dd.mm.yy, e.g. '27.10.26'")
    cm_no: str = Field(description="Cash memo / bill number, or '-' if none")
    firm: str = Field(description="M/s column: shop name and address, or the labour hand receipt line")
    amount: float


class VoucherGroup(BaseModel):
    description: str = Field(description="The approval / purpose these bills belong to")
    entries: List[VoucherEntry]

    @property
    def total(self) -> float:
        return sum(to_number(e.amount) for e in self.entries)


class HandReceipt(BaseModel):
    voucher_no: str = ""
    dated: str = ""
    division: str = "Civil Works Division"
    sub_division: str = "S/Division -I Civil"
    pay_by_me: str = "Mr. Nazir Ahmed Nizamani / Supervisor (Colony) HESCO Hyd."
    paid_through: str = "the Executive Engineer (CWD) HESCO, Hyderabad"
    purpose: str = ("For Unforeseen expenditures incurred to meet the routine misc. repair and "
                    "maintenance works and services are as follows:")
    groups: List[VoucherGroup]
    signatory: str = "Supervisor (Civil)"

    @property
    def total(self) -> float:
        return sum(g.total for g in self.groups)

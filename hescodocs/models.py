"""Data for the three document types.

Gemini fills these from photos; you correct them on the review screen;
the generators turn them into DOCX. Amounts and totals are always
computed from quantity x rate, never taken from the AI.

Text fields may use **bold** and *italic* markers.
Noting paragraphs may use these tokens, which the generator fills in:
    {AMOUNT}        -> Rs. 29,670/- (Rupees Twenty-Nine Thousand Six Hundred Seventy Only)
    {AMOUNT_SHORT}  -> Rs. 29,670/- only
    {CLAUSE}        -> 10.20
    {NATURE}        -> other contingent expenditure not covered under specific items (non-recurring)
    {AUTHORITY}     -> Executive Engineer (CWD)   (lowest competent for the total, or the one chosen)
"""
from __future__ import annotations

from typing import List

from pydantic import BaseModel, Field

from .money import to_number


# ---------------------------------------------------------------- Noting sheet
class NotingItem(BaseModel):
    description: str = Field(description="Item name, e.g. 'G.I. Union'")
    quantity: float = Field(description="Number only, e.g. 2")
    unit: str = Field(description="Unit as written: 'No.', 'Set', 'Kg', 'Rft', 'Job', etc.")
    rate: float = Field(description="Rate in rupees, number only")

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
    clause: str = Field(
        default="",
        description="Clause number from the Book of Financial Powers list, e.g. '10.20'. Empty if none fits.")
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

    @property
    def total(self) -> float:
        if any(s.items for s in self.sections):
            return sum(s.total for s in self.sections)
        return to_number(self.lump_sum)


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

"""HESCO Hand Receipt (voucher / FS) generator. Uses templates/hand_receipt_template.docx."""
from __future__ import annotations

import copy
from pathlib import Path

from docx import Document
from docx.oxml import OxmlElement
from docx.oxml.ns import qn

from . import docx_utils as du
from .models import HandReceipt
from .money import amount_in_words, fmt

TEMPLATE = Path(__file__).resolve().parent.parent / "templates" / "hand_receipt_template.docx"
BLANK = "___________"


def _runs(p):
    return [r for r in p.findall(qn("w:r")) if r.find(qn("w:t")) is not None]


def build_hand_receipt(data: HandReceipt, out_path: str | Path, template: str | Path = TEMPLATE) -> Path:
    doc = Document(str(template))
    body = doc.element.body
    els = list(body)
    voucher_p, _title, _cash, _cheque, payme_p, _blank, amount_p, purpose_p, table = els[0:9]

    # ---- voucher / division line
    rpr = copy.deepcopy(du.first_rpr(voucher_p))
    du.clear_text_runs(voucher_p)
    voucher_p.append(du.make_run(
        f" Voucher No: {data.voucher_no or BLANK}\tDated: {data.dated or BLANK}\t\tDivision: {data.division}", rpr))
    br = OxmlElement("w:r"); br.append(OxmlElement("w:br")); voucher_p.append(br)
    voucher_p.append(du.make_run(f" Sub-Division: {data.sub_division}", rpr))

    # ---- pay by me
    runs = _runs(payme_p)
    runs[-1].find(qn("w:t")).text = data.pay_by_me

    # ---- amount sentence
    runs = _runs(amount_p)
    normal_rpr = copy.deepcopy(runs[0].find(qn("w:rPr")))
    bold_rpr = copy.deepcopy(runs[1].find(qn("w:rPr")))
    du.clear_text_runs(amount_p)
    amount_p.append(du.make_run(f"Received payment through {data.paid_through}, the sum of ", normal_rpr))
    amount_p.append(du.make_run(f"Rs. {fmt(data.total)} ( {amount_in_words(data.total)}).", bold_rpr))

    # ---- purpose
    runs = _runs(purpose_p)
    runs[0].find(qn("w:t")).text = f"Name of work or purpose for which the payment is made {data.purpose}"
    for r in runs[1:]:
        purpose_p.remove(r)

    # ---- table
    _fill_table(table, data)

    # ---- signatory (the 'Supervisor (Civil)' paragraph)
    for p in body.findall(qn("w:p")):
        t = "".join(x.text or "" for x in p.iter(qn("w:t")))
        if t.strip() == "Supervisor (Civil)":
            _runs(p)[0].find(qn("w:t")).text = data.signatory
            break

    out_path = Path(out_path)
    doc.save(str(out_path))
    return out_path


def _fill_table(table, data: HandReceipt):
    rows = table.findall(qn("w:tr"))
    proto_first, proto_cont, proto_total = (copy.deepcopy(rows[1]), copy.deepcopy(rows[2]),
                                            copy.deepcopy(rows[-1]))
    for r in rows[1:]:
        table.remove(r)

    for g_no, group in enumerate([g for g in data.groups if g.entries], 1):
        single = len(group.entries) == 1
        for e_no, entry in enumerate(group.entries):
            tr = copy.deepcopy(proto_first if e_no == 0 else proto_cont)
            du.row_height_at_least(tr)
            c = du.cells(tr)
            if e_no == 0:
                du.set_cell(c[0], str(g_no))
                du.set_cell(c[4], group.description)
                if single:
                    du.set_vmerge(c[0], None)
                    du.set_vmerge(c[4], None)
            du.set_cell(c[1], entry.date)
            du.set_cell(c[2], entry.cm_no or "-")
            du.set_cell(c[3], entry.firm)
            du.set_cell(c[5], fmt(entry.amount))
            table.append(tr)

    tr = copy.deepcopy(proto_total)
    du.set_cell(du.cells(tr)[5], fmt(data.total))
    table.append(tr)

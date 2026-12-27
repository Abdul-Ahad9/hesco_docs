"""HESCO Hand Receipt (voucher / FS) generator. Uses templates/hand_receipt_template.docx."""
from __future__ import annotations

import copy
from pathlib import Path

from docx import Document
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm
from docx.text.paragraph import Paragraph

from . import docx_utils as du
from .models import HandReceipt
from .money import amount_in_words, fmt

TEMPLATE = Path(__file__).resolve().parent.parent / "templates" / "hand_receipt_template.docx"
BLANK = "___________"


def _runs(p):
    return [r for r in p.findall(qn("w:r")) if r.find(qn("w:t")) is not None]


def build_hand_receipt(data: HandReceipt, out_path: str | Path, template: str | Path = TEMPLATE) -> Path:
    data = data.merged()                  # one approval = one S. No., with all its vendors
    doc = Document(str(template))
    # the template has no bottom margin, so a long list of bills would run off the paper
    doc.sections[0].bottom_margin = Cm(1.5)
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
    amount_p.append(du.make_run(f"Rs. {fmt(data.total)} ({amount_in_words(data.total)}).", bold_rpr))

    # ---- purpose
    runs = _runs(purpose_p)
    runs[0].find(qn("w:t")).text = (
        f"Name of work or purpose for which the payment is made: {data.purpose}")
    for r in runs[1:]:
        purpose_p.remove(r)

    # ---- table
    _fill_table(table, data)

    # ---- signature block: kept together on one page, template leftovers ("," and "3") removed
    tail = els[9:]
    blanks = [p for p in tail[1:7] if p.tag == qn("w:p") and not "".join(x.text or "" for x in p.iter(qn("w:t")))]
    for p in blanks[4:]:                  # four blank lines are enough room to sign
        body.remove(p)
        tail.remove(p)
    for p in tail:
        if p.tag != qn("w:p"):
            continue
        t = "".join(x.text or "" for x in p.iter(qn("w:t"))).strip()
        if t == "Supervisor (Civil)":
            _runs(p)[0].find(qn("w:t")).text = data.signatory
        elif t == "Signature of Pay":
            _runs(p)[-1].find(qn("w:t")).text = "Signature of Payee"
        elif t in (",", "3"):
            for r in _runs(p):
                p.remove(r)
        Paragraph(p, None).paragraph_format.keep_with_next = True

    out_path = Path(out_path)
    doc.save(str(out_path))
    return out_path


def _flag(tr, tag: str):
    """Row property such as w:cantSplit or w:tblHeader."""
    trpr = tr.find(qn("w:trPr"))
    if trpr is None:
        trpr = OxmlElement("w:trPr")
        tr.insert(0, trpr)
    if trpr.find(qn(tag)) is None:
        trpr.insert(0, OxmlElement(tag))


def _even(tr):
    """The sample row mixes 8 pt dates with 9 pt text and has uneven spacing: make every bill row alike."""
    du.row_height_at_least(tr)
    _flag(tr, "w:cantSplit")
    for tag in ("w:sz", "w:szCs"):
        for el in tr.iter(qn(tag)):
            el.set(qn("w:val"), "18")
    for sp in tr.iter(qn("w:spacing")):
        if sp.getparent().tag == qn("w:pPr"):
            sp.set(qn("w:before"), "20")
            sp.set(qn("w:after"), "20")
            sp.set(qn("w:line"), "240")
            sp.set(qn("w:lineRule"), "auto")
    for f in tr.iter(qn("w:rFonts")):      # the samples name fonts that don't exist ("Calibiri", "Google Sans")
        for k in ("w:ascii", "w:hAnsi"):
            if f.get(qn(k)) is not None:
                del f.attrib[qn(k)]


def _total_row(proto, label: str, amount: float):
    """'label' right-aligned across the first five columns, then the amount."""
    tr = copy.deepcopy(proto)
    _flag(tr, "w:cantSplit")
    c = du.cells(tr)
    width = 0
    for tc in c[:5]:
        width += int(tc.find(qn("w:tcPr")).find(qn("w:tcW")).get(qn("w:w")))
    for tc in c[:4]:
        tr.remove(tc)
    pr = c[4].find(qn("w:tcPr"))
    tcw = pr.find(qn("w:tcW"))
    tcw.set(qn("w:w"), str(width))
    span = OxmlElement("w:gridSpan")
    span.set(qn("w:val"), "5")
    tcw.addnext(span)
    du.set_cell(c[4], label)
    du.set_cell(c[5], fmt(amount))
    va = c[5].find(qn("w:tcPr")).find(qn("w:vAlign"))
    if va is None:
        va = OxmlElement("w:vAlign")
        c[5].find(qn("w:tcPr")).append(va)
    va.set(qn("w:val"), "center")
    return tr


def _fill_table(table, data: HandReceipt):
    rows = table.findall(qn("w:tr"))
    proto_first, proto_cont, proto_total = (copy.deepcopy(rows[1]), copy.deepcopy(rows[2]),
                                            copy.deepcopy(rows[-1]))
    _flag(rows[0], "w:tblHeader")          # headings repeat when the bills run onto a second page
    _even(proto_first)
    _even(proto_cont)
    for r in rows[1:]:
        table.remove(r)

    for g_no, group in enumerate(data.groups, 1):
        single = len(group.entries) == 1
        for e_no, entry in enumerate(group.entries):
            tr = copy.deepcopy(proto_first if e_no == 0 else proto_cont)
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
        if data.subtotals and len(data.groups) > 1:
            table.append(_total_row(proto_total, f"Sub-Total ({g_no})", group.total))

    table.append(_total_row(proto_total, "Total Expenditure (Rs.)", data.total))

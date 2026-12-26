"""Labour payment Hand Receipt generator (built in code to match your Aftab / Rahbar receipts)."""
from __future__ import annotations

from pathlib import Path

from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT, WD_CELL_VERTICAL_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt

from .docx_utils import parse_markup
from .models import LabourReceipt
from .money import amount_in_words, fmt

SERIF = "Times New Roman"
SANS = "Arial"


def _roman(n: int) -> str:
    vals = [(10, "x"), (9, "ix"), (5, "v"), (4, "iv"), (1, "i")]
    out = ""
    for v, s in vals:
        while n >= v:
            out += s
            n -= v
    return f"({out})"


def _font(run, name=SERIF, size=11, bold=None, italic=None, underline=None):
    run.font.name = name
    run._element.get_or_add_rPr().get_or_add_rFonts().set(qn("w:eastAsia"), name)
    run.font.size = Pt(size)
    if bold is not None:
        run.bold = bold
    if italic is not None:
        run.italic = italic
    if underline is not None:
        run.underline = underline


def _para(doc, text="", size=11, bold=False, align=None, space_after=6, line=1.15, name=SERIF):
    p = doc.add_paragraph()
    pf = p.paragraph_format
    pf.space_after = Pt(space_after)
    pf.space_before = Pt(0)
    pf.line_spacing = line
    if align is not None:
        p.alignment = align
    for chunk, b, i in parse_markup(text):
        _font(p.add_run(chunk), name, size, bold=(b or bold), italic=i or None)
    return p


def _borders(table):
    tbl_pr = table._tbl.tblPr
    borders = OxmlElement("w:tblBorders")
    for side in ("top", "left", "bottom", "right", "insideH", "insideV"):
        el = OxmlElement(f"w:{side}")
        el.set(qn("w:val"), "single")
        el.set(qn("w:sz"), "4")
        el.set(qn("w:color"), "000000")
        borders.append(el)
    tbl_pr.append(borders)


def _cell(cell, text, bold=False, align=WD_ALIGN_PARAGRAPH.LEFT, size=9.5):
    cell.text = ""
    p = cell.paragraphs[0]
    p.alignment = align
    p.paragraph_format.space_after = Pt(1)
    p.paragraph_format.space_before = Pt(1)
    _font(p.add_run(text), SANS, size, bold=bold)
    cell.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.CENTER


def _row_flags(row, header=False):
    """Rows never split across pages; the heading row repeats on the next page."""
    trpr = row._tr.get_or_add_trPr()
    trpr.append(OxmlElement("w:cantSplit"))
    if header:
        trpr.append(OxmlElement("w:tblHeader"))


def _table(doc, data: LabourReceipt):
    """Payment details. The Period column appears only when dates are given for some row."""
    C, L = WD_ALIGN_PARAGRAPH.CENTER, WD_ALIGN_PARAGRAPH.LEFT
    period = any(r.period.strip() for r in data.rows)
    cols = [("S. No.", 1.4, C), ("Description of Work", 5.0, L), ("Quantity", 4.6, C),
            ("Rate (Rs.)", 2.6, C), ("Amount (Rs.)", 2.9, C)]
    if period:
        cols = [("S. No.", 1.5, C), ("Description of Work", 3.5, L), ("Period", 2.4, C),
                ("Quantity", 4.6, C), ("Rate (Rs.)", 2.1, C), ("Amount (Rs.)", 2.6, C)]
    widths = [Cm(w) for _, w, _ in cols]
    t = doc.add_table(rows=1, cols=len(cols))
    t.alignment = WD_TABLE_ALIGNMENT.CENTER
    t.autofit = False
    _borders(t)
    for gc, w in zip(t._tbl.tblGrid.findall(qn("w:gridCol")), widths):
        gc.set(qn("w:w"), str(int(w.twips)))
    _row_flags(t.rows[0], header=True)
    for c, (head, _, _), w in zip(t.rows[0].cells, cols, widths):
        _cell(c, head, bold=True, align=C)
        c.width = w
    for n, row in enumerate(data.rows, 1):
        r = t.add_row()
        _row_flags(r)
        vals = [_roman(n), row.description, row.quantity_text, fmt(row.rate), fmt(row.amount)]
        if period:
            vals.insert(2, row.period.strip() or "-")
        for c, v, (_, _, al), w in zip(r.cells, vals, cols, widths):
            _cell(c, v, align=al)
            c.width = w
    r = t.add_row()
    _row_flags(r)
    cs, last = r.cells, len(cols) - 1
    merged = cs[0].merge(cs[last - 1])
    _cell(merged, "Total Amount Received (Rs.)", bold=True, align=WD_ALIGN_PARAGRAPH.RIGHT)
    _cell(cs[last], fmt(data.total), bold=True, align=C)
    merged.width = Cm(sum(w.cm for w in widths[:-1]))
    cs[last].width = widths[-1]


def build_labour_receipt(data: LabourReceipt, out_path: str | Path) -> Path:
    doc = Document()
    sec = doc.sections[0]
    sec.page_width, sec.page_height = Cm(21.59), Cm(27.94)
    sec.left_margin = sec.right_margin = Cm(2.54)
    sec.top_margin = sec.bottom_margin = Cm(2.0)

    total = data.total
    C = WD_ALIGN_PARAGRAPH.CENTER

    p = _para(doc, align=C, space_after=18)
    _font(p.add_run("HAND RECEIPT"), SERIF, 14, bold=True, underline=True)

    date = data.date.strip() or "___ / ___ / 20___"
    _para(doc, f"**Date: {date}**", space_after=18)

    cnic = data.cnic.strip() or "____________________"
    work = data.work_text.strip().rstrip(".,:; ")
    body = (f"I, **{data.receiver_name} S/o {data.father_name}**, holder of **CNIC No. {cnic}**, "
            f"hereby acknowledge having received a sum of **Rs. {fmt(total)} ({amount_in_words(total)})** from "
            f"**{data.payer_text}**, on account of **labour charges** for {work}")
    body += ", **as detailed below:**" if data.has_table else "."
    _para(doc, body, line=1.5, align=WD_ALIGN_PARAGRAPH.JUSTIFY, space_after=6)
    if data.has_table:
        p = _para(doc, "**Payment Details**", name=SANS, size=10, space_after=6)
        p.paragraph_format.keep_with_next = True
        _table(doc, data)
        _para(doc, "", space_after=12)

    tail = [
        _para(doc, "The above-mentioned amount has been received in full against the labour work carried out "
                   "at the said location.", space_after=6, align=WD_ALIGN_PARAGRAPH.JUSTIFY),
        _para(doc, "**This receipt is issued for record and official purposes.**", space_after=44),
        _para(doc, "**Receiver’s Signature / Thumb Impression:** _______________________", space_after=8),
        _para(doc, f"**Name:** {data.receiver_name}", space_after=8),
        _para(doc, f"**S/o:** {data.father_name}", space_after=8),
        _para(doc, f"**CNIC No.:** {data.cnic.strip() or '_______________________'}", space_after=50),
        _para(doc, "**Payer’s Signature:** _______________________", space_after=8),
        _para(doc, f"**Name:** {data.payer_signature_name}", space_after=8),
    ]
    for p in tail[:-1]:
        p.paragraph_format.keep_with_next = True   # signatures never land alone on a second page

    out_path = Path(out_path)
    doc.save(str(out_path))
    return out_path

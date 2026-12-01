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
from .money import amount_in_words, fmt, fmt_qty

SERIF = "Times New Roman"
SANS = "Arial"
BLANK = "____________________"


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


def _cell(cell, text, bold=False, align=WD_ALIGN_PARAGRAPH.LEFT, size=9):
    cell.text = ""
    p = cell.paragraphs[0]
    p.alignment = align
    p.paragraph_format.space_after = Pt(1)
    p.paragraph_format.space_before = Pt(1)
    _font(p.add_run(text), SANS, size, bold=bold)
    cell.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.CENTER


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

    cnic = data.cnic.strip() or "________________"
    body = (f"I, **{data.receiver_name} S/o {data.father_name}** bearing **CNIC: {cnic}**, "
            f"hereby acknowledge receipt of **Rs. {fmt(total)} ({amount_in_words(total)})** from "
            f"**{data.payer_text}**, against the **labour charges** for {data.work_text.rstrip('.,: ')}, "
            f"**as detailed below:**")
    _para(doc, body, line=1.5, align=WD_ALIGN_PARAGRAPH.JUSTIFY, space_after=2)
    _para(doc, "**Payment Details**", name=SANS, size=10, space_after=6)

    widths = [Cm(1.4), Cm(5.0), Cm(4.6), Cm(2.6), Cm(2.9)]
    t = doc.add_table(rows=1, cols=5)
    t.alignment = WD_TABLE_ALIGNMENT.CENTER
    t.autofit = False
    _borders(t)
    for gc, w in zip(t._tbl.tblGrid.findall(qn("w:gridCol")), widths):
        gc.set(qn("w:w"), str(int(w.twips)))
    for c, h, w in zip(t.rows[0].cells, ["S. No", "Description of Work", "Quantity", "Rate (Rs.)",
                                         "Amount (Rs.)"], widths):
        _cell(c, h, bold=True, align=C)
        c.width = w
    for n, row in enumerate(data.rows, 1):
        lab = "Labourer" if row.labourers == 1 else "Labourers"
        day = "Day" if row.days == 1 else "Days"
        cs = t.add_row().cells
        vals = [_roman(n), row.description, f"{fmt_qty(row.labourers)} {lab} × {fmt_qty(row.days)} {day}",
                fmt(row.rate), fmt(row.amount)]
        aligns = [C, WD_ALIGN_PARAGRAPH.LEFT, C, C, C]
        for c, v, a, w in zip(cs, vals, aligns, widths):
            _cell(c, v, align=a)
            c.width = w
    cs = t.add_row().cells
    _cell(cs[0], "")
    merged = cs[1].merge(cs[3])
    _cell(merged, "Total Amount Received", bold=True)
    _cell(cs[4], fmt(total), bold=True, align=C)
    cs[0].width = widths[0]
    merged.width = Cm(sum(w.cm for w in widths[1:4]))
    cs[4].width = widths[4]

    _para(doc, "", space_after=18)
    _para(doc, "The above-mentioned amount has been received in full against the labour work "
               "carried out at the above-mentioned location.", space_after=6)
    _para(doc, "**This receipt is issued for record and official purposes.**", space_after=48)

    _para(doc, "**Receiver’s Signature:** _______________________", space_after=8)
    _para(doc, f"**Name:** {data.receiver_name}", space_after=8)
    _para(doc, f"**S/O:** {data.father_name}", space_after=8)
    _para(doc, f"**CNIC No:** {data.cnic.strip() or '_______________________'}", space_after=60)

    _para(doc, "**Payer’s Signature:** _______________________", space_after=8)
    _para(doc, f"**Name:** {data.payer_signature_name}", space_after=8)

    out_path = Path(out_path)
    doc.save(str(out_path))
    return out_path

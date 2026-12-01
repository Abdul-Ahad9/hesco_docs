"""Noting Sheet generator. Uses templates/noting_template.docx (your NS-Nazeer_176.docx)."""
from __future__ import annotations

import copy
import re
import string
from pathlib import Path

from docx import Document
from docx.oxml.ns import qn

from . import docx_utils as du
from . import powers
from .models import Noting
from .money import amount_in_words, fmt, fmt_qty

TEMPLATE = Path(__file__).resolve().parent.parent / "templates" / "noting_template.docx"


def fill_tokens(text: str, data: Noting, book: powers.Book | None = None) -> str:
    total = data.total
    clause, nature, authority = powers.resolve(book or powers.load_book(), data.clause, data.authority, total)
    full = f"**Rs. {fmt(total)} ({amount_in_words(total)})**"
    short = f"**Rs. {fmt(total)} only**"
    return ((text or "").replace("{AMOUNT_SHORT}", short).replace("{AMOUNT}", full)
            .replace("{CLAUSE}", clause).replace("{NATURE}", nature).replace("{AUTHORITY}", authority))


def _text_runs(p_el):
    return [r for r in p_el.findall(qn("w:r")) if r.find(qn("w:t")) is not None]


def build_noting(data: Noting, out_path: str | Path, template: str | Path = TEMPLATE) -> Path:
    doc = Document(str(template))
    body = doc.element.body
    els = list(body)
    subject_p, p1, p2, intro_p, table, a1, a2, a3, a4 = els[0:9]

    # ---- subject line (keeps the margin lines drawn in this paragraph)
    runs = _text_runs(subject_p)
    label_rpr = copy.deepcopy(runs[0].find(qn("w:rPr")))
    subj_rpr = copy.deepcopy(runs[-1].find(qn("w:rPr")))
    du.clear_text_runs(subject_p)
    subject_p.append(du.make_run("Subject:\t", label_rpr))
    du.write_markup(subject_p, data.subject.strip().upper(), subj_rpr)

    # ---- prototypes
    body_rpr = copy.deepcopy(du.first_rpr(p1))
    proto_num = copy.deepcopy(p1)
    proto_intro = copy.deepcopy(intro_p)
    intro_rpr = copy.deepcopy(du.first_rpr(intro_p))
    for el in (p1, p2, intro_p, a1, a2, a3, a4):
        body.remove(el)

    book = powers.load_book()

    def numbered(text):
        p = copy.deepcopy(proto_num)
        du.clear_text_runs(p)
        du.write_markup(p, fill_tokens(text, data, book), body_rpr)
        return p

    anchor = subject_p
    def insert(el):
        nonlocal anchor
        anchor.addnext(el)
        anchor = el

    for text in data.paragraphs_before:
        if text.strip():
            insert(numbered(text))

    has_table = any(s.items for s in data.sections)
    if has_table:
        intro = copy.deepcopy(proto_intro)
        du.clear_text_runs(intro)
        du.write_markup(intro, data.table_intro or "The estimated expenditure is as under:", intro_rpr)
        insert(intro)
        body.remove(table)
        _fill_table(table, data)
        insert(table)
    else:
        body.remove(table)

    for text in data.paragraphs_after:
        if text.strip():
            insert(numbered(text))

    out_path = Path(out_path)
    doc.save(str(out_path))
    return out_path


def _fill_table(table, data: Noting):
    rows = table.findall(qn("w:tr"))
    proto_title = copy.deepcopy(rows[1])
    proto_item = copy.deepcopy(rows[2])
    proto_sub = copy.deepcopy(rows[4])
    proto_grand = copy.deepcopy(rows[-1])
    for r in rows[1:]:
        table.remove(r)

    sections = [s for s in data.sections if s.items]
    multi = len(sections) > 1
    letters = string.ascii_uppercase

    for si, sec in enumerate(sections):
        letter = letters[si % 26]
        title = re.sub(r"^\s*[A-Z][.)]\s*", "", sec.title or "").strip()
        if title:
            tr = copy.deepcopy(proto_title)
            du.set_cell(du.cells(tr)[0], f"{letter}. {title}" if multi else title)
            table.append(tr)
        for n, item in enumerate(sec.items, 1):
            tr = copy.deepcopy(proto_item)
            c = du.cells(tr)
            qty = fmt_qty(item.quantity) + (f" {item.unit.strip()}" if item.unit.strip() else "")
            du.set_cell(c[0], f"{n:02d}")
            du.set_cell(c[1], item.description)
            du.set_cell(c[2], qty)
            du.set_cell(c[3], fmt(item.rate))
            du.set_cell(c[4], fmt(item.amount))
            table.append(tr)
        if multi:
            tr = copy.deepcopy(proto_sub)
            c = du.cells(tr)
            du.set_cell(c[0], "")
            du.set_cell(c[1], f"Sub-Total ({letter})")
            du.set_cell(c[2], fmt(sec.total))
            table.append(tr)

    tr = copy.deepcopy(proto_grand)
    c = du.cells(tr)
    du.set_cell(c[0], "")
    label = f"Grand Total ({'+'.join(letters[:len(sections)])})" if multi else "Total"
    du.set_cell(c[1], label)
    du.set_cell(c[2], f"Rs. {fmt(data.total)}")
    table.append(tr)

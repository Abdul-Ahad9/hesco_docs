"""Low-level helpers for filling your own DOCX files while keeping their formatting."""
from __future__ import annotations

import copy
import re
from typing import Optional

from docx.oxml import OxmlElement
from docx.oxml.ns import qn

_MARK = re.compile(r"(\*\*.+?\*\*|\*.+?\*)")


def parse_markup(text: str):
    """'a **b** *c*' -> [('a ', False, False), ('b', True, False), (' ', ..), ('c', False, True)]"""
    out = []
    for part in _MARK.split(text or ""):
        if not part:
            continue
        if part.startswith("**") and part.endswith("**") and len(part) > 4:
            out.append((part[2:-2], True, False))
        elif part.startswith("*") and part.endswith("*") and len(part) > 2:
            out.append((part[1:-1], False, True))
        else:
            out.append((part, False, False))
    return out


def _set_flag(rpr, tag: str, on: Optional[bool]):
    if on is None:
        return
    for el in rpr.findall(qn(tag)):
        rpr.remove(el)
    el = OxmlElement(tag)
    if not on:
        el.set(qn("w:val"), "false")
    # keep schema order loosely: bold/italic go near the start of rPr
    rpr.insert(0 if tag == "w:b" else min(1, len(rpr)), el)


def make_run(text: str, rpr_template=None, bold: Optional[bool] = None,
             italic: Optional[bool] = None):
    r = OxmlElement("w:r")
    rpr = copy.deepcopy(rpr_template) if rpr_template is not None else OxmlElement("w:rPr")
    _set_flag(rpr, "w:i", italic)
    _set_flag(rpr, "w:b", bold)
    r.append(rpr)
    # tabs inside text become real tab elements
    pieces = text.split("\t")
    for i, piece in enumerate(pieces):
        if i:
            r.append(OxmlElement("w:tab"))
        if piece:
            t = OxmlElement("w:t")
            t.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
            t.text = piece
            r.append(t)
    return r


def first_rpr(p_el):
    for r in p_el.findall(qn("w:r")):
        rpr = r.find(qn("w:rPr"))
        if rpr is not None and r.find(qn("w:t")) is not None:
            return rpr
    for r in p_el.findall(qn("w:r")):
        rpr = r.find(qn("w:rPr"))
        if rpr is not None:
            return rpr
    return None


def clear_text_runs(p_el):
    """Remove text runs but keep runs that hold drawings (e.g. the margin lines)."""
    for r in list(p_el.findall(qn("w:r"))):
        mc = "{http://schemas.openxmlformats.org/markup-compatibility/2006}AlternateContent"
        if r.find(".//" + qn("w:drawing")) is None and r.find(".//" + mc) is None \
                and r.find(".//" + qn("w:pict")) is None:
            p_el.remove(r)


def write_markup(p_el, text: str, rpr_template=None, base_bold: bool = False):
    """Append runs for text with **bold**/*italic* markers to paragraph element."""
    for chunk, b, i in parse_markup(text):
        p_el.append(make_run(chunk, rpr_template, bold=True if (b or base_bold) else None,
                             italic=True if i else None))


def set_paragraph(p_el, text: str, rpr_template=None, base_bold: bool = False):
    if rpr_template is None:
        rpr_template = first_rpr(p_el)
        rpr_template = copy.deepcopy(rpr_template) if rpr_template is not None else None
    clear_text_runs(p_el)
    write_markup(p_el, text, rpr_template, base_bold)


# ----------------------------------------------------------------- tables
def cells(tr):
    return tr.findall(qn("w:tc"))


def set_cell(tc, text: str, bold: Optional[bool] = None):
    """Replace a cell's text, keeping its first paragraph's formatting."""
    paras = tc.findall(qn("w:p"))
    if not paras:
        p = OxmlElement("w:p")
        tc.append(p)
        paras = [p]
    p = paras[0]
    for extra in paras[1:]:
        tc.remove(extra)
    rpr = first_rpr(p)
    if rpr is None:
        ppr = p.find(qn("w:pPr"))
        rpr = ppr.find(qn("w:rPr")) if ppr is not None else None
    rpr = copy.deepcopy(rpr) if rpr is not None else None
    for r in list(p.findall(qn("w:r"))):
        p.remove(r)
    lines = (text or "").split("\n")
    for n, line in enumerate(lines):
        if n:
            br = OxmlElement("w:r")
            br.append(OxmlElement("w:br"))
            p.append(br)
        for chunk, b, i in parse_markup(line):
            p.append(make_run(chunk, rpr, bold=True if (b or bold) else (False if bold is False else None),
                              italic=True if i else None))


def set_vmerge(tc, value: Optional[str]):
    """value: 'restart', 'continue' or None (no merge)."""
    tcpr = tc.find(qn("w:tcPr"))
    if tcpr is None:
        tcpr = OxmlElement("w:tcPr")
        tc.insert(0, tcpr)
    for el in tcpr.findall(qn("w:vMerge")):
        tcpr.remove(el)
    if value:
        vm = OxmlElement("w:vMerge")
        if value == "restart":
            vm.set(qn("w:val"), "restart")
        # place right after tcW
        tcw = tcpr.find(qn("w:tcW"))
        idx = list(tcpr).index(tcw) + 1 if tcw is not None else 0
        tcpr.insert(idx, vm)


def row_height_at_least(tr):
    """Sample rows use exact heights; switch to 'at least' so long text never gets cut off."""
    trpr = tr.find(qn("w:trPr"))
    if trpr is None:
        return
    for h in trpr.findall(qn("w:trHeight")):
        h.set(qn("w:hRule"), "atLeast")
        try:
            if int(h.get(qn("w:val"))) > 400:
                h.set(qn("w:val"), "400")
        except (TypeError, ValueError):
            pass

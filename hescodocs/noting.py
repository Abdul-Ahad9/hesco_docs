"""Noting Sheet generator. Uses templates/noting_template.docx (your NS-Nazeer_176.docx)."""
from __future__ import annotations

import copy
import re
import string
from pathlib import Path

from docx import Document
from docx.oxml.ns import qn
from docx.shared import Pt

from . import docx_utils as du
from . import powers
from .models import Noting
from .money import amount_in_words, fmt, fmt_qty

TEMPLATE = Path(__file__).resolve().parent.parent / "templates" / "noting_template.docx"


def fill_tokens(text: str, data: Noting, book: powers.Book | None = None) -> str:
    total = data.total
    r = powers.resolve(book or powers.load_book(), data.clause_parts(), data.authority, data.register_id, total)
    full = f"Rs. {fmt(total)} ({amount_in_words(total)})"
    short = f"Rs. {fmt(total)} only"
    text = _bold_amounts(text or "")
    if r["many"]:
        text = re.sub(r"\bClause(\**\s*\{CLAUSE\})", r"Clauses\1", text)
        text = re.sub(r"\bclause(\**\s*\{CLAUSE\})", r"clauses\1", text)
    # "accord approval for {NATURE}" -> "accord administrative approval of ..." / "accord approval for ..."
    text = re.sub(r"\baccord (?:the )?approval (?:for|of) \{NATURE\}", lambda _: "accord " + r["accord"], text)
    return (text.replace("{AMOUNT_SHORT}", short).replace("{AMOUNT}", full)
            .replace("{CLAUSE}", r["clause"]).replace("{NATURE}", r["nature"])
            .replace("{AUTHORITY}", r["authority"]))


def _bold_amounts(text: str) -> str:
    """Amounts always print bold. Put ** around the amount tokens that are not inside bold text already."""
    parts = re.split(r"(\*\*.+?\*\*)", text)
    return "".join(p if p.startswith("**") and p.endswith("**") and len(p) > 4 else
                   re.sub(r"(\{AMOUNT(?:_SHORT)?\})", r"**\1**", p) for p in parts)


def tidy(text: str) -> str:
    """Light clean-up of a paragraph: single spaces, no space before punctuation, a capital first
    letter and a full stop at the end. **bold** markers are left in place."""
    t = re.sub(r"[ \t]+", " ", (text or "").strip())
    t = re.sub(r" +([,.;:)])", r"\1", t)
    t = re.sub(r"\( +", "(", t)
    t = re.sub(r"([,;])(?=[A-Za-z])", r"\1 ", t)
    t = re.sub(r"\binfront of\b", "in front of", t)
    t = re.sub(r"\b([A-Za-z]{2,}) \1\b(?!-)", lambda m: m.group(0) if m.group(1).lower() in ("that", "had")
               else m.group(1), t)                      # "the the" -> "the"
    t = re.sub(r"\bRs\.?\s*(?=\d)", "Rs. ", t)
    t = re.sub(r"\.{2,}(?=\**$)", ".", t)
    m = re.match(r"^(\**)([a-z])", t)
    if m:
        t = m.group(1) + m.group(2).upper() + t[m.end():]
    if t and not re.search(r"[.:?!]\**$", t):
        t = re.sub(r"(\**)$", r".\1", t, count=1)
    return t


def _text_runs(p_el):
    return [r for r in p_el.findall(qn("w:r")) if r.find(qn("w:t")) is not None]


# Signing space above each signature title, in points (28pt ~ 1 cm).
# SUP_*: between the last point and "Supervisor (Civil)".  STEP_*: above each of SDO, XEN, ...
# On a one-page noting the space left on the page is shared out between MIN and MAX;
# when even MIN doesn't fit on one page, DEFAULT is used and the noting runs onto the next page.
SUP_MIN, SUP_MAX, SUP_DEFAULT = 24, 56, 36
STEP_MIN, STEP_MAX, STEP_DEFAULT = 30, 90, 40
COMPACT_ROW = 250      # twips: smallest table row with the "compact" setting
COMPACT_SUP, COMPACT_STEP = 20, 24
TALL_PAGE = 1580       # pt: Word allows 22 inches
COMPACT_BOTTOM = 40    # pt: bottom margin with the "compact" setting
BOTTOM_SAFETY = 1    # pt kept free above the bottom margin, so rounding never pushes a line over


def _plain(el) -> str:
    return "".join(t.text or "" for t in el.iter(qn("w:t"))).strip()


def _squash(s: str) -> str:
    return re.sub(r"\s+", " ", s or "").strip()


def build_noting(data: Noting, out_path: str | Path, template: str | Path = TEMPLATE,
                 paginate: bool = True) -> Path:
    """Build the noting. With paginate=True (and LibreOffice installed), trial PDFs are used to lay out
    the signatures:
    - if the noting fits on one page with the minimum signing space, the room left on the page is
      shared out between the signatures (up to a maximum), so it stays on one page;
    - otherwise normal spacing is used, and if the last page would hold only signatures, a page break
      and the repeated Subject go just before the first signature that spilled over."""
    from .pdf import find_soffice
    if not paginate or not find_soffice():
        return _build(data, out_path, template)[0]

    low = _minimum(data)
    out_path, labels = _build(data, out_path, template, spacing=low)
    texts, last_y, bottom = _measure(out_path, labels[-1])
    if len(texts) == 1 and last_y is not None:
        free = last_y - bottom - BOTTOM_SAFETY
        sup, step = _share(max(free, 0), len(labels) - 1, low)
        _build(data, out_path, template, spacing=(sup, step))
        if len(_pages(out_path)) == 1:
            return out_path
        _build(data, out_path, template, spacing=low)   # rounding surprise: stay tight
        return out_path

    out_path, labels = _build(data, out_path, template)
    label = _overflow_label(_pages(out_path), labels)
    if not label:
        return out_path
    # Break before the first spilled signature; if that leaves an empty page (a signature's
    # writing space spilled on its own), break one signature earlier.
    for i in range(labels.index(label), -1, -1):
        _build(data, out_path, template, split_before=labels[i])
        if not any(_is_empty(p) for p in _pages(out_path)):
            break
    return out_path


def _share(free: float, steps: int, low: tuple = (SUP_MIN, STEP_MIN)) -> tuple[float, float]:
    """Share `free` points between the Supervisor gap and `steps` equal gaps above SDO, XEN, ...
    Each gap grows by the same amount until it reaches its maximum."""
    sup, step, left = float(low[0]), float(low[1]), free
    for _ in range(2):                    # second round hands on what a capped gap couldn't take
        open_sup, open_step = sup < SUP_MAX, steps > 0 and step < STEP_MAX
        share = left / ((1 if open_sup else 0) + (steps if open_step else 0) or 1)
        if open_sup:
            add = min(share, SUP_MAX - sup)
            sup, left = sup + add, left - add
        if open_step:
            add = min(share, STEP_MAX - step)
            step, left = step + add, left - add * steps
    return sup, step


def _trial_pdf(docx_path: Path):
    import shutil
    import tempfile

    from pypdf import PdfReader

    from .pdf import docx_to_pdf
    tmp = tempfile.mkdtemp()
    try:
        trial = Path(tmp) / "trial.docx"
        shutil.copy(docx_path, trial)
        reader = PdfReader(str(docx_to_pdf(trial)))
        _ = [p.extract_text() for p in reader.pages]   # read fully before the temp folder goes
        return reader
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _pages(docx_path: Path) -> list[str]:
    """Text of each page, via a trial PDF made by LibreOffice."""
    return [_squash(p.extract_text() or "") for p in _trial_pdf(docx_path).pages]


def _measure(docx_path: Path, last_label: str):
    """-> (page texts, height of the last signature title above the page bottom in pt (or None),
    bottom margin in pt). Heights are measured from the bottom edge of the page, as PDFs do."""
    reader = _trial_pdf(docx_path)
    texts, ys = [], []
    for page in reader.pages:
        found = []

        def visit(text, cm, tm, font, size, found=found):
            if last_label.split()[0] in (text or ""):
                found.append(tm[5] * cm[3] + cm[5] if cm else tm[5])

        texts.append(_squash(page.extract_text(visitor_text=visit) or ""))
        ys.append(min(found) if found else None)
    bottom = Document(str(docx_path)).sections[0].bottom_margin.pt
    return texts, ys[-1], bottom


def _is_empty(page: str) -> bool:
    return not re.search(r"[A-Za-z0-9]", page.replace("NOTING SHEET", ""))


def _overflow_label(pages: list[str], labels: list[str]) -> str | None:
    """Signature label that starts a signatures-only last page, or None."""
    if len(pages) < 2:
        return None
    last = pages[-1]
    rest = last.replace("NOTING SHEET", "")
    for lab in labels:
        rest = rest.replace(lab, "")
    if re.search(r"[A-Za-z]", re.sub(r"\d+\s*\.", "", rest)):
        return None                       # the last page also has noting text: fine as it is
    return next((lab for lab in labels if lab in last), None)


def _continued_subject(subject_p):
    """Copy of the Subject line (without its drawn margin lines) that starts a new page."""
    from docx.text.paragraph import Paragraph
    p = copy.deepcopy(subject_p)
    mc = "{http://schemas.openxmlformats.org/markup-compatibility/2006}AlternateContent"
    for r in list(p.findall(qn("w:r"))):
        if r.find(".//" + qn("w:drawing")) is not None or r.find(".//" + mc) is not None \
                or r.find(".//" + qn("w:pict")) is not None:
            p.remove(r)
    fmt_ = Paragraph(p, None).paragraph_format
    fmt_.page_break_before = True
    fmt_.space_after = Pt(18)
    return p


def page_count(data: Noting) -> tuple[int, float]:
    """(pages, points of height by which it is too long for one page). Needs LibreOffice.
    The height is taken from a trial on a very tall page, so signatures and their signing space count too."""
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        pages = len(_pages(build_noting(data, Path(tmp) / "n.docx")))
        if pages == 1:
            return 1, 0
        path, labels = _build(data, Path(tmp) / "tall.docx", spacing=_minimum(data))
        doc = Document(str(path))
        extra = Pt(TALL_PAGE) - doc.sections[0].page_height
        doc.sections[0].page_height = Pt(TALL_PAGE)
        doc.save(str(path))
        texts, last_y, bottom = _measure(path, labels[-1])
    if len(texts) > 1 or last_y is None:
        return pages, float(TALL_PAGE)
    return pages, max(extra / 12700 - (last_y - bottom) + BOTTOM_SAFETY + 3, 1)   # 3: below the baseline


def _minimum(data: Noting) -> tuple[float, float]:
    """Smallest signing space (above the Supervisor, above each officer)."""
    return (COMPACT_SUP, COMPACT_STEP) if data.compact else (SUP_MIN, STEP_MIN)


def _build(data: Noting, out_path: str | Path, template: str | Path = TEMPLATE,
           split_before: str | None = None,
           spacing: tuple[float, float] | None = None) -> tuple[Path, list[str]]:
    """Write the DOCX. Returns (path, signature titles in order)."""
    doc = Document(str(template))
    body = doc.element.body
    els = list(body)
    subject_p, p1, p2, intro_p, table, a1, a2, a3, a4 = els[0:9]

    if data.compact:
        doc.sections[0].bottom_margin = Pt(COMPACT_BOTTOM)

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
        du.write_markup(p, tidy(fill_tokens(text, data, book)), body_rpr)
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
        du.write_markup(intro, tidy(data.table_intro or "The estimated expenditure is as under:"), intro_rpr)
        insert(intro)
        body.remove(table)
        _fill_table(table, data)
        insert(table)
    else:
        body.remove(table)

    for text in data.paragraphs_after:
        if text.strip():
            insert(numbered(text))

    # ---- signature block: Supervisor, then the numbered chain SDO ... approving authority.
    # The template's blank lines are dropped; the signing space is the space above each title,
    # so it can be sized to the room left on the page.
    from docx.text.paragraph import Paragraph
    sig = [e for e in els[9:] if e.tag == qn("w:p")]
    labels = [e for e in sig if _plain(e)]
    if labels:
        for e in sig:
            if not _plain(e):
                body.remove(e)
        chain = [x.strip() for x in data.signatories if x.strip()] or powers.signature_chain(
            book, data.clause_parts(), data.authority, data.register_id)
        if data.prepared_by.strip() and data.prepared_by.strip() != _plain(labels[0]):
            du.set_paragraph(labels[0], data.prepared_by.strip())
        if chain and len(labels) >= 2:
            # rebuild the numbered titles from the template's SDO line, up to the approving authority
            proto_label = copy.deepcopy(labels[1])
            label_rpr = copy.deepcopy(du.first_rpr(labels[1]))
            for e in labels[1:]:
                body.remove(e)
            anchor = labels[0]
            labels = labels[:1]
            for title in chain:
                new = copy.deepcopy(proto_label)
                du.clear_text_runs(new)
                new.append(du.make_run(title, label_rpr))
                anchor.addnext(new)
                anchor = new
                labels.append(new)
        sup_gap, step_gap = spacing or (SUP_DEFAULT, STEP_DEFAULT)
        for i, e in enumerate(labels):
            pf = Paragraph(e, None).paragraph_format
            pf.space_before = Pt(sup_gap if i == 0 else step_gap)
            pf.space_after = Pt(0)
            for cs in e.pPr.findall(qn("w:contextualSpacing")):   # would cancel the space above
                e.pPr.remove(cs)
        if split_before:
            target = next((e for e in labels if _squash(_plain(e)) == split_before), None)
            if target is not None:
                target.addprevious(_continued_subject(subject_p))

    out_path = Path(out_path)
    doc.save(str(out_path))
    return out_path, [_squash(_plain(e)) for e in labels]


def _fit_row(tr):
    """The template's rows have an exact height, which cuts a long description to its first line.
    Make the height a minimum instead, and drop the space after each cell's text (the exact height
    used to hide it), so one-line rows keep their size and long ones grow."""
    du.row_height_at_least(tr)
    for sp in tr.iter(qn("w:spacing")):
        if sp.getparent().tag == qn("w:pPr"):
            sp.set(qn("w:after"), "0")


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
            _fit_row(tr)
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
            _fit_row(tr)
            table.append(tr)
        if multi:
            tr = copy.deepcopy(proto_sub)
            c = du.cells(tr)
            du.set_cell(c[0], "")
            du.set_cell(c[1], f"Sub-Total ({letter})")
            du.set_cell(c[2], fmt(sec.total))
            _fit_row(tr)
            table.append(tr)

    if data.compact:
        for h in table.iter(qn("w:trHeight")):
            h.set(qn("w:val"), str(min(int(h.get(qn("w:val"))), COMPACT_ROW)))
            h.set(qn("w:hRule"), "atLeast")
        for sp in table.iter(qn("w:spacing")):
            if sp.getparent().tag == qn("w:pPr"):
                sp.set(qn("w:before"), "0")
                sp.set(qn("w:after"), "0")
                sp.set(qn("w:line"), "240")
                sp.set(qn("w:lineRule"), "auto")

    tr = copy.deepcopy(proto_grand)
    c = du.cells(tr)
    du.set_cell(c[0], "")
    label = f"Grand Total ({'+'.join(letters[:len(sections)])})" if multi else "Total"
    du.set_cell(c[1], label)
    du.set_cell(c[2], f"Rs. {fmt(data.total)}")
    _fit_row(tr)
    table.append(tr)

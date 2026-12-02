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
    clause, nature, authority = powers.resolve(book or powers.load_book(), data.clause, data.authority, total,
                                               data.register_id)
    full = f"**Rs. {fmt(total)} ({amount_in_words(total)})**"
    short = f"**Rs. {fmt(total)} only**"
    return ((text or "").replace("{AMOUNT_SHORT}", short).replace("{AMOUNT}", full)
            .replace("{CLAUSE}", clause).replace("{NATURE}", nature).replace("{AUTHORITY}", authority))


def _text_runs(p_el):
    return [r for r in p_el.findall(qn("w:r")) if r.find(qn("w:t")) is not None]


SIG_GAP = 3   # blank lines between the last point and the Supervisor's signature
SIG_STEP = 5  # blank lines between one numbered signature (SDO, XEN, ...) and the next


def _plain(el) -> str:
    return "".join(t.text or "" for t in el.iter(qn("w:t"))).strip()


def _squash(s: str) -> str:
    return re.sub(r"\s+", " ", s or "").strip()


def build_noting(data: Noting, out_path: str | Path, template: str | Path = TEMPLATE,
                 paginate: bool = True) -> Path:
    """Build the noting. With paginate=True (and LibreOffice installed) a trial PDF is made; if the
    last page would hold only signatures, the document is rebuilt with a page break and the Subject
    repeated just before the first signature that spilled over."""
    out_path, labels = _build(data, out_path, template)
    if not paginate:
        return out_path
    from .pdf import find_soffice
    if not find_soffice():
        return out_path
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


def _pages(docx_path: Path) -> list[str]:
    """Text of each page, via a trial PDF made by LibreOffice."""
    import shutil
    import tempfile

    from pypdf import PdfReader

    from .pdf import docx_to_pdf
    with tempfile.TemporaryDirectory() as tmp:
        trial = Path(tmp) / "trial.docx"
        shutil.copy(docx_path, trial)
        return [_squash(p.extract_text() or "") for p in PdfReader(str(docx_to_pdf(trial))).pages]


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


def _build(data: Noting, out_path: str | Path, template: str | Path = TEMPLATE,
           split_before: str | None = None) -> tuple[Path, list[str]]:
    """Write the DOCX. Returns (path, signature titles in order)."""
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

    # ---- signature block: Supervisor, SDO, XEN with blank lines for signing
    sig = [e for e in els[9:] if e.tag == qn("w:p")]
    labels = [e for e in sig if _plain(e)]
    if labels:
        first, last = sig.index(labels[0]), sig.index(labels[-1])
        for e in sig[:max(0, first - SIG_GAP)] + sig[last + 1:]:
            body.remove(e)                # less space after the last point; no trailing blank page
        sig = sig[max(0, first - SIG_GAP):last + 1]
        if len(labels) >= 3:              # writing space between numbered signatures (template has 7 lines)
            between = sig[sig.index(labels[1]) + 1:sig.index(labels[2])]
            for e in between[SIG_STEP:]:
                body.remove(e)
                sig.remove(e)
        chain = powers.signature_chain(book, data.clause, data.authority, data.total, data.register_id)
        if chain and len(labels) >= 3:
            # template: Supervisor, SDO, XEN. Rebuild the numbered part up to the approving authority,
            # reusing the template's numbered title line and the writing space that follows the SDO.
            proto_label = copy.deepcopy(labels[1])
            label_rpr = copy.deepcopy(du.first_rpr(labels[1]))
            gap = [copy.deepcopy(e) for e in sig[sig.index(labels[1]) + 1:sig.index(labels[2])]]
            for e in sig[sig.index(labels[1]):]:
                body.remove(e)
            anchor = sig[sig.index(labels[1]) - 1]
            labels = labels[:1]
            for i, title in enumerate(chain):
                new = ([copy.deepcopy(g) for g in gap] if i else []) + [copy.deepcopy(proto_label)]
                du.clear_text_runs(new[-1])
                new[-1].append(du.make_run(title, label_rpr))
                for e in new:
                    anchor.addnext(e)
                    anchor = e
                labels.append(new[-1])
        if split_before:
            target = next((e for e in labels if _squash(_plain(e)) == split_before), None)
            if target is not None:
                if target is labels[0]:   # the Supervisor signs above his title: move his blank lines too
                    target = sig[max(0, first - SIG_GAP)]
                target.addprevious(_continued_subject(subject_p))

    out_path = Path(out_path)
    doc.save(str(out_path))
    return out_path, [_squash(_plain(e)) for e in labels]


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

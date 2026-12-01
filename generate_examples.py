"""Regenerate every example in examples/ into output/ (DOCX + PDF). Run: python generate_examples.py"""
import json
from pathlib import Path

from hescodocs import DOC_TYPES
from hescodocs.pdf import docx_to_pdf

out = Path("output"); out.mkdir(exist_ok=True)
for f in sorted(Path("examples").glob("*.json")):
    kind = {"noting": "noting", "labour": "labour", "voucher": "voucher"}[f.stem.split("_")[0]]
    _, model, build = DOC_TYPES[kind]
    data = model.model_validate(json.loads(f.read_text(encoding="utf-8")))
    docx = build(data, out / f"{f.stem}.docx")
    pdf = docx_to_pdf(docx)
    print(f"{f.name:28s} total = {data.total:>10,.0f}  ->  {pdf}")

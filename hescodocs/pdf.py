"""DOCX -> PDF using LibreOffice (the same program your samples were made with)."""
from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from pathlib import Path

_CANDIDATES = [
    r"C:\Program Files\LibreOffice\program\soffice.exe",
    r"C:\Program Files (x86)\LibreOffice\program\soffice.exe",
    "/Applications/LibreOffice.app/Contents/MacOS/soffice",
]


def find_soffice() -> str | None:
    env = os.environ.get("SOFFICE_PATH")
    if env and Path(env).exists():
        return env
    for name in ("soffice", "libreoffice"):
        p = shutil.which(name)
        if p:
            return p
    for c in _CANDIDATES:
        if Path(c).exists():
            return c
    return None


def docx_to_pdf(docx_path: str | Path) -> Path:
    soffice = find_soffice()
    if not soffice:
        raise RuntimeError("LibreOffice not found. Install it from libreoffice.org "
                           "or set SOFFICE_PATH in .env")
    docx_path = Path(docx_path).resolve()
    outdir = docx_path.parent
    # separate profile dir so it works even while LibreOffice is open on your desktop
    with tempfile.TemporaryDirectory() as profile:
        subprocess.run(
            [soffice, f"-env:UserInstallation=file:///{Path(profile).as_posix().lstrip('/')}",
             "--headless", "--convert-to", "pdf", "--outdir", str(outdir), str(docx_path)],
            check=True, capture_output=True, timeout=120)
    pdf = docx_path.with_suffix(".pdf")
    if not pdf.exists():
        raise RuntimeError("PDF conversion failed")
    return pdf

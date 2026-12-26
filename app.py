"""HESCO Document Maker: photo -> review -> DOCX + PDF.

Run:  streamlit run app.py
"""
from __future__ import annotations

import hmac
import os
from pathlib import Path

import streamlit as st

ROOT = Path(__file__).resolve().parent


def load_env():
    env = ROOT / ".env"
    if env.exists():
        for line in env.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


load_env()

from ui import common, editor, pages  # noqa: E402

LOGO = str(ROOT / "ui" / "logo.png")
st.set_page_config(page_title="HESCO Document Maker", page_icon=LOGO, layout="wide")
st.html(common.CSS)


def check_password() -> bool:
    pw = os.environ.get("APP_PASSWORD", "")
    if not pw or st.session_state.get("authed"):
        return True
    _, mid, _ = st.columns([1, 1.2, 1])
    with mid:
        st.image(LOGO, width=150)
        st.title("HESCO Document Maker")
        with st.form("login"):
            entered = st.text_input("Password", type="password")
            if st.form_submit_button("Sign in", type="primary", width="stretch"):
                if hmac.compare_digest(entered.encode(), pw.encode()):
                    st.session_state.authed = True
                    st.rerun()
                st.error("Wrong password.")
    return False


if not check_password():
    st.stop()

st.logo(LOGO, size="large")
st.session_state.pages = {
    "make": st.Page(editor.page, title="Make a document", icon=":material/edit_document:", url_path="make",
                    default=True),
    "library": st.Page(pages.library, title="Saved documents", icon=":material/folder_open:", url_path="documents"),
    "register": st.Page(pages.register, title="Approvals register", icon=":material/fact_check:",
                        url_path="register"),
    "powers": st.Page(pages.powers_page, title="Financial powers", icon=":material/account_balance:",
                      url_path="powers"),
    "settings": st.Page(pages.settings, title="Settings", icon=":material/settings:", url_path="settings"),
}
st.navigation(list(st.session_state.pages.values())).run()

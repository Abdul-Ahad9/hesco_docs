"""Settings: AI keys, models and standing instructions.

Read from output/settings.json (saved on the Settings page), then from the environment / .env.
Keys are never sent to the browser and are left out of backups.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FILE = ROOT / "output" / "settings.json"

_ENV = {"openai_key": "OPENAI_API_KEY", "gemini_key": "GEMINI_API_KEY",
        "openai_model": "OPENAI_MODEL", "gemini_model": "GEMINI_MODEL"}
DEFAULTS = {"openai_model": "gpt-6.2-sol", "gemini_model": "gemini-flash-latest"}
NAMES = (*_ENV, "standing")


def load_env(path: Path = ROOT / ".env"):
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


def _saved() -> dict:
    try:
        return json.loads(FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def get(name: str) -> str:
    v = _saved().get(name) or os.environ.get(_ENV.get(name, ""), "")
    if v.startswith("paste-your"):
        v = ""
    return v or DEFAULTS.get(name, "")


def put(changes: dict):
    data = {**_saved(), **{k: str(v).strip() for k, v in changes.items() if k in NAMES}}
    FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = FILE.with_suffix(".tmp")
    tmp.touch(mode=0o600)
    tmp.write_text(json.dumps({k: v for k, v in data.items() if v}, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(FILE)

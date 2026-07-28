from __future__ import annotations

import json
import os
import secrets
import string
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
CONFIG_PATH = ROOT / "config.json"
EXAMPLE_PATH = ROOT / "config.example.json"


def _default_roots() -> list[str]:
    roots: list[str] = []
    home = Path.home()
    if home.exists():
        roots.append(str(home))
    if os.name == "nt":
        for letter in string.ascii_uppercase:
            drive = Path(f"{letter}:\\")
            if drive.exists():
                roots.append(str(drive))
    else:
        roots.append("/")
    # preserve order, drop dupes
    seen: set[str] = set()
    unique: list[str] = []
    for r in roots:
        key = os.path.normcase(os.path.abspath(r))
        if key not in seen:
            seen.add(key)
            unique.append(r)
    return unique


def ensure_config() -> dict[str, Any]:
    if not CONFIG_PATH.exists():
        data = json.loads(EXAMPLE_PATH.read_text(encoding="utf-8"))
        data["password"] = secrets.token_urlsafe(10)
        data["session_secret"] = secrets.token_urlsafe(32)
        data["roots"] = _default_roots()
        CONFIG_PATH.write_text(json.dumps(data, indent=2), encoding="utf-8")
        return data
    return json.loads(CONFIG_PATH.read_text(encoding="utf-8"))


def load_config() -> dict[str, Any]:
    data = ensure_config()
    if not data.get("roots"):
        data["roots"] = _default_roots()
    if not data.get("session_secret"):
        data["session_secret"] = secrets.token_urlsafe(32)
    data.setdefault("gmail", "")
    data.setdefault("gmail_app_password", "")
    data.setdefault("totp_secret", "")
    data.setdefault("totp_enabled", True)
    return data


def save_config(data: dict[str, Any]) -> None:
    CONFIG_PATH.write_text(json.dumps(data, indent=2), encoding="utf-8")


def reload_config() -> dict[str, Any]:
    """Always read latest config.json from disk."""
    return load_config()

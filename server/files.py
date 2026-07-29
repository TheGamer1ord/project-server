from __future__ import annotations

import os
import re
from pathlib import Path


INVALID_WIN = re.compile(r'[<>:"|?*]')
DIGIT_RUN = re.compile(r"(\d+)")


def natural_key(name: str) -> tuple:
    """Sort so page2 comes before page10 instead of after page100."""
    return tuple(
        (0, int(part), "") if part.isdigit() else (1, 0, part)
        for part in DIGIT_RUN.split(name.casefold())
        if part != ""
    )


def normalize_roots(roots: list[str]) -> list[Path]:
    out: list[Path] = []
    seen: set[str] = set()
    for raw in roots:
        p = Path(raw).expanduser().resolve()
        key = os.path.normcase(str(p))
        if key not in seen and p.exists():
            seen.add(key)
            out.append(p)
    return out


def is_within_roots(path: Path, roots: list[Path]) -> bool:
    try:
        resolved = path.resolve()
    except OSError:
        return False
    for root in roots:
        try:
            resolved.relative_to(root)
            return True
        except ValueError:
            continue
    return False


def safe_join(root: Path, relative: str) -> Path | None:
    relative = relative.replace("\\", "/").lstrip("/")
    if ".." in Path(relative).parts:
        return None
    if INVALID_WIN.search(relative):
        return None
    candidate = (root / relative).resolve()
    try:
        candidate.relative_to(root.resolve())
    except ValueError:
        return None
    return candidate


def human_size(num: int) -> str:
    units = ["B", "KB", "MB", "GB", "TB"]
    size = float(num)
    for unit in units:
        if size < 1024 or unit == units[-1]:
            if unit == "B":
                return f"{int(size)} {unit}"
            return f"{size:.1f} {unit}"
        size /= 1024
    return f"{num} B"

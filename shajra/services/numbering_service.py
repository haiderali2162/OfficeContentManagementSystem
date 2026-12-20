"""Killa/square numbering helpers.

Pure Python (no Qt/Flet). Handles split killa numbers like 7/1, 7/2, 7/1/1.
"""

from __future__ import annotations

import re

_KILLA_NUMBER_RE = re.compile(r"^[A-Za-z0-9]+(?:/[A-Za-z0-9]+)*$")


def normalize_killa_number(value: str) -> str:
    """Normalize whitespace and separators for a killa number."""
    value = str(value or "").strip()
    value = value.replace("\\", "/")
    value = re.sub(r"\s*/\s*", "/", value)
    # Keep repeated slashes so invalid input is not silently accepted.
    return value.strip("/")


def is_valid_killa_number(value: str) -> bool:
    value = normalize_killa_number(value)
    return bool(value and _KILLA_NUMBER_RE.fullmatch(value))


def parse_killa_number(value: str) -> list[str]:
    """Return slash-separated parts. Raises ValueError for invalid numbers."""
    normalized = normalize_killa_number(value)
    if not is_valid_killa_number(normalized):
        raise ValueError(f"Invalid killa number: {value!r}")
    return normalized.split("/")


def parent_killa_number(value: str) -> str | None:
    parts = parse_killa_number(value)
    if len(parts) <= 1:
        return None
    return "/".join(parts[:-1])


def split_killa_number(value: str, parts: int = 2) -> list[str]:
    """Suggest child numbers for a divided killa.

    Example: 7 -> ['7/1', '7/2']; 7/1 -> ['7/1/1', '7/1/2'].
    """
    if parts < 2:
        raise ValueError("parts must be >= 2")
    normalized = normalize_killa_number(value)
    if not is_valid_killa_number(normalized):
        raise ValueError(f"Invalid killa number: {value!r}")
    return [f"{normalized}/{i}" for i in range(1, parts + 1)]


def next_killa_number(existing: list[str], base_number: str) -> str:
    """Suggest next split number for base_number given existing numbers."""
    base = normalize_killa_number(base_number)
    if not is_valid_killa_number(base):
        raise ValueError(f"Invalid killa number: {base_number!r}")
    used = {normalize_killa_number(n) for n in existing if normalize_killa_number(n)}
    n = 1
    while True:
        candidate = f"{base}/{n}"
        if candidate not in used:
            return candidate
        n += 1

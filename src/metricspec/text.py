from __future__ import annotations

import re
import unicodedata

RTL_RE = re.compile(r"[\u0590-\u08ff\ufb1d-\ufdff\ufe70-\ufefc]")


def text_direction(value: str | None) -> str:
    """Return an HTML direction hint for user-authored text."""
    if not value:
        return "auto"
    for char in value:
        bidi = unicodedata.bidirectional(char)
        if bidi in {"R", "AL", "AN"}:
            return "rtl"
        if bidi == "L":
            return "ltr"
    return "auto"


def contains_rtl(value: str | None) -> bool:
    return bool(value and RTL_RE.search(value))


def normalize_metric_name(value: str) -> str:
    normalized = value.lower().replace("&", "and")
    normalized = re.sub(r"[^a-z0-9]+", "_", normalized)
    normalized = re.sub(r"_+", "_", normalized).strip("_")
    for suffix in ("_finance", "_product", "_growth", "_ops", "_board", "_v2"):
        if normalized.endswith(suffix):
            normalized = normalized[: -len(suffix)]
    return normalized


def slugify(value: str) -> str:
    normalized = normalize_metric_name(value)
    return normalized or "new_metric"

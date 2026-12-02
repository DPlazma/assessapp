"""Sanitize and display helpers for report rich-text body content."""

from __future__ import annotations

import re

import bleach
from django.utils.html import escape, linebreaks
from django.utils.safestring import mark_safe

ALLOWED_TAGS = [
    "p",
    "br",
    "strong",
    "b",
    "em",
    "i",
    "u",
    "ul",
    "ol",
    "li",
]
ALLOWED_ATTRIBUTES: dict = {}

_TAG_RE = re.compile(r"<[a-zA-Z/]")


def looks_like_html(value: str) -> bool:
    return bool(_TAG_RE.search(value or ""))


def sanitize_report_html(value: str) -> str:
    """Allow a small rich-text subset; strip everything else."""
    text = value or ""
    if not looks_like_html(text):
        return text
    return bleach.clean(
        text,
        tags=ALLOWED_TAGS,
        attributes=ALLOWED_ATTRIBUTES,
        strip=True,
    )


def content_to_html(value: str):
    """Return safe HTML for PDF / display. Plain text keeps line breaks."""
    text = value or ""
    if looks_like_html(text):
        return mark_safe(sanitize_report_html(text))
    return mark_safe(linebreaks(escape(text)))

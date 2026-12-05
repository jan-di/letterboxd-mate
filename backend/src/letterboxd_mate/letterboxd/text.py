"""Letterboxd review texts are simple HTML; channels get plain text."""

import html
import re

_BREAK = re.compile(r"<br\s*/?>|</p>\s*<p[^>]*>|</p>|</li>", re.IGNORECASE)
_TAG = re.compile(r"<[^>]+>")
_BLANK_LINES = re.compile(r"\n{3,}")


def plain_text(markup: str) -> str:
    text = _BREAK.sub("\n", markup)
    text = html.unescape(_TAG.sub("", text))
    return _BLANK_LINES.sub("\n\n", text).strip()

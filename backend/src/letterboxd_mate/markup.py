"""Safe markup for review texts: Letterboxd sends HTML; we keep only formatting that both
Telegram and the web can show and drop everything else (its text stays)."""

import html
import re
from html.parser import HTMLParser

# Telegram's HTML subset, minus what the web would not need. Everything else is unwrapped.
ALLOWED = {
    "b",
    "strong",
    "i",
    "em",
    "u",
    "ins",
    "s",
    "strike",
    "del",
    "a",
    "code",
    "pre",
    "blockquote",
}
LEAF = {"code", "pre"}  # Telegram: no other formatting inside, and not inside other formatting
DROPPED = {"script", "style"}  # with their content
PARAGRAPH_END = {"p", "div", "h1", "h2", "h3", "h4", "h5", "h6"}
_LINK = re.compile(r"https?://", re.IGNORECASE)
_BLANK_LINES = re.compile(r"\n{3,}")


class _Safe(HTMLParser):
    def __init__(self, limit: int | None, allow_code: bool):
        super().__init__(convert_charrefs=True)
        self.limit, self.allow_code = limit, allow_code
        self.parts: list[str] = []
        self.stack: list[str] = []  # the open tags we emitted
        self.ignored: dict[str, int] = {}  # allowed tags we left out, still open
        self.dropping = 0  # inside <script>/<style>
        self.count = 0  # visible characters so far
        self.truncated = False

    def _refuse(self, tag: str, attrs) -> bool:
        if tag in LEAF:
            return not self.allow_code or bool(self.stack)
        if any(t in LEAF for t in self.stack):
            return True
        if tag == "blockquote":
            return "blockquote" in self.stack
        if tag == "a":
            href = (dict(attrs).get("href") or "").strip()
            return "a" in self.stack or not _LINK.match(href)
        return False

    def handle_starttag(self, tag, attrs):
        if tag in DROPPED:
            self.dropping += 1
        elif self.dropping or self.truncated:
            return
        elif tag == "br":
            self.parts.append("\n")
        elif tag in ALLOWED:
            if self._refuse(tag, attrs):
                self.ignored[tag] = self.ignored.get(tag, 0) + 1
                return
            if tag == "a":
                href = html.escape(dict(attrs)["href"].strip(), quote=True)
                self.parts.append(f'<a href="{href}">')
            else:
                self.parts.append(f"<{tag}>")
            self.stack.append(tag)

    def handle_endtag(self, tag):
        if tag in DROPPED:
            self.dropping = max(0, self.dropping - 1)
        elif self.dropping or self.truncated:
            return
        elif self.ignored.get(tag):
            self.ignored[tag] -= 1
        elif tag in self.stack:
            while self.stack:
                self.parts.append(f"</{self.stack[-1]}>")
                if self.stack.pop() == tag:
                    break
        elif tag in PARAGRAPH_END:
            self.parts.append("\n\n")
        elif tag == "li":
            self.parts.append("\n")

    def handle_data(self, data):
        if self.dropping or self.truncated:
            return
        if self.limit is not None and self.count + len(data) > self.limit:
            data = data[: max(self.limit - self.count, 0)]
            self.truncated = True
        self.count += len(data)
        self.parts.append(html.escape(data, quote=False))

    def result(self) -> str:
        if self.truncated:
            self.parts.append("…")
        while self.stack:
            self.parts.append(f"</{self.stack.pop()}>")
        return _BLANK_LINES.sub("\n\n", "".join(self.parts)).strip()


def safe_html(markup: str, *, limit: int | None = None, allow_code: bool = True) -> str:
    """The formatting we allow (bold, italic, underline, strikethrough, links to http(s), code,
    quotes) and line breaks; all other tags are removed, their text stays. `limit`: at most that
    many visible characters (the result is shortened with "…", open tags are closed).
    `allow_code`: False also unwraps code and pre."""
    parser = _Safe(limit, allow_code)
    parser.feed(markup)
    parser.close()
    return parser.result()

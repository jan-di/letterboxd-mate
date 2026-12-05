"""How messages look in Telegram (docs/spec/channels.md#presentation).

Pure functions: a typed message in, the chat messages to send out. The format is the one of the
earlier Telegram bot (letterboxd-followbot), character for character, so changes here are
changes of what users see.
"""

import html
import math
from dataclasses import dataclass

from telegram.helpers import escape_markdown

from ..markup import safe_html
from .types import Activity, ActivityFilm, MessageData, NextUnwatched, SourceRef

MARKDOWN = "MarkdownV2"
HTML = "HTML"
TEXT_LIMIT = 4096  # Telegram: characters of a text message
REVIEW_LIMIT = 3500  # leaves room for the title and the HTML escaping

# The order of a dynamic list as named by the earlier bot: "by " + the API's order name.
SORT_NAMES = {
    "film_name": "Film Name",
    "release_latest": "Release Date Latest First",
    "release_earliest": "Release Date Earliest First",
    "rating_high": "Average Rating High To Low",
    "rating_low": "Average Rating Low To High",
    "duration_longest": "Film Duration Longest First",
    "duration_shortest": "Film Duration Shortest First",
    "popularity": "Film Popularity",
    "popularity_week": "Film Popularity This Week",
    "popularity_month": "Film Popularity This Month",
    "popularity_year": "Film Popularity This Year",
}
HISTOGRAM_CHARS = "　▁▂▃▄▅▆▇█"


@dataclass(frozen=True)
class ChatMessage:
    """One message in the chat. With `photo_url` it is a photo and `text` its caption."""

    text: str
    parse_mode: str
    silent: bool = False
    photo_url: str | None = None


def esc(text: str) -> str:
    return escape_markdown(text, version=2)


def link(label: str, url: str) -> str:
    """A MarkdownV2 link; inside the URL only `)` and `\\` need escaping."""
    return f"[{label}]({url.replace(chr(92), chr(92) * 2).replace(')', chr(92) + ')')})"


def render(data: MessageData) -> list[ChatMessage]:
    if isinstance(data, Activity):
        return activity(data)
    if isinstance(data, NextUnwatched):
        return next_unwatched(data)
    raise ValueError(f"No Telegram presentation for message type {data.TYPE!r}")


# --- next unwatched --------------------------------------------------------------------


def _order_name(sort: str | None) -> str:
    return "by " + SORT_NAMES.get(sort or "", (sort or "").replace("_", " ").title())


def _source_link(source: SourceRef) -> str:
    """The linked name of the source: the list, or the order of a dynamic list with its limit."""
    if source.kind == "list":
        return link(esc(source.name or ""), source.url)
    return f"{link(esc(_order_name(source.sort)), source.url)} \\(Top {source.limit}\\)"


def next_unwatched(m: NextUnwatched) -> list[ChatMessage]:
    """The intro names the Letterboxd user (a workspace has several); the film is shown as in
    an activity message, with its rank in front of the title."""
    name = esc(m.user.display_name)
    source = _source_link(m.source)
    if m.film and m.rank:
        caption = f"⏭️ Next for {name} on {source}:\n"
        caption += f"\\#{esc(str(m.rank))} " + _film_lines(m.film)
        return [ChatMessage(caption, MARKDOWN, photo_url=m.film.poster_url)]
    caption = f"🏁 {name} is done with {source}:\n"
    caption += (
        "_No more unwatched films found on this list\\._"
        if m.source.kind == "list"
        else "_No more unwatched films found\\._"
    )
    return [ChatMessage(caption, MARKDOWN)]


# --- activity ----------------------------------------------------------------------------


def stars(rating: float) -> str:
    full = math.floor(rating)
    return "★" * full + "½" * math.ceil(rating - full)


def abbreviate(number: int | float) -> str:
    suffixes = ["", "K", "M", "B"]
    i = 0
    while number >= 1000:
        number /= 1000
        i += 1
    return f"{round(number, 1)}{suffixes[i]}"


def histogram(counts: list[int]) -> str:
    biggest = max(counts, default=0)
    if biggest == 0:
        return "[" + "　" * 10 + "]"
    return "[" + "".join(HISTOGRAM_CHARS[math.ceil(c / biggest * 8)] for c in counts) + "]"


def _film_lines(film: ActivityFilm) -> str:
    out = link(esc(film.name), film.url)
    if film.year:
        out += f" \\({film.year}\\)"
    out += "\n"
    if film.directors:
        director = film.directors[0]
        if len(film.directors) > 1:
            director += f" +{len(film.directors) - 1}"
        out += esc(director) + "\n"
    if film.histogram or film.rating is not None:
        line = histogram(film.histogram) if film.histogram else ""
        if film.rating is not None:
            line += f" {round(film.rating, 1)}"
        out += esc(line.strip()) + "\n"
    if film.watches is not None and film.likes is not None and film.reviews is not None:
        out += esc(
            f"👁️ {abbreviate(film.watches)} ❤️ {abbreviate(film.likes)} "
            f"🗒️ {abbreviate(film.reviews)}\n"
        )
    return out


def _log_lines(a: Activity) -> str:
    line = ""
    if a.rating is not None:
        line += esc(stars(a.rating))
    if a.liked:
        line += esc(" ❤️")
    if a.rewatch:
        line += esc(" 🔄")
    if a.review:
        line += esc(" 📝")
    out = line.strip() + "\n"
    if a.tags:
        out += " ".join(esc(f"#{t}") for t in a.tags) + "\n"
    return out


def _caption(a: Activity) -> str:
    name = esc(a.user.display_name)
    possessive = esc((a.pronoun.possessive if a.pronoun else None) or "their")
    match a.kind:
        case "diary":
            return (
                f"📖 {name} added to {possessive} diary:\n"
                + _log_lines(a)
                + "\n"
                + _film_lines(a.film)
            )
        case "review":
            return f"📝 {name} reviewed:\n" + _log_lines(a) + "\n" + _film_lines(a.film)
        case "watchlist":
            return f"⌛ {name} added to {possessive} watchlist:\n\n" + _film_lines(a.film)
        case "like":
            return f"❤️ {name} liked:\n\n" + _film_lines(a.film)
        case "rating":
            stars_line = esc(stars(a.rating)) + "\n" if a.rating is not None else ""
            return f"⭐ {name} rated:\n" + stars_line + "\n" + _film_lines(a.film)
    raise ValueError(f"Unknown activity kind {a.kind!r}")


def _review(a: Activity) -> ChatMessage | None:
    if a.review is None:
        return None
    title = "📝 Review:"
    markup = a.review.html if a.review.html is not None else html.escape(a.review.text, quote=False)
    # Code cannot sit inside a spoiler in Telegram.
    text = safe_html(markup, limit=REVIEW_LIMIT, allow_code=not a.review.spoilers)
    if a.review.spoilers:
        title += " 🚨 Spoiler Alert 🚨"
        text = f"<tg-spoiler>{text}</tg-spoiler>"
    return ChatMessage(f"{title}\n{text}", HTML, silent=True)


def _ranks(a: Activity) -> ChatMessage | None:
    lists = [r for r in a.ranks if r.source.kind == "list"]
    films = [r for r in a.ranks if r.source.kind == "dynamic_list"]
    text = ""
    if lists:
        text += "📂 Appears in tracked lists:\n"
        text += "".join(esc(f"#{r.rank} {r.source.name}\n") for r in lists)
    if lists and films:
        text += "\n"
    if films:
        text += "🎬 Appears in tracked films:\n"
        text += "".join(
            esc(f"#{r.rank} {_order_name(r.source.sort)} (Top {r.source.limit})\n") for r in films
        )
    return ChatMessage(text, MARKDOWN, silent=True) if text else None


def activity(a: Activity) -> list[ChatMessage]:
    out = [ChatMessage(_caption(a), MARKDOWN, photo_url=a.film.poster_url)]
    out += [m for m in (_review(a), _ranks(a)) if m is not None]
    return out


def check_message(workspace_name: str) -> ChatMessage:
    return ChatMessage(
        "✅ Test message\nThis chat receives the messages of the workspace "
        f"*{esc(workspace_name)}*\\.",
        MARKDOWN,
        silent=True,
    )


def start_message(connected_to: list[str]) -> ChatMessage:
    """The answer to /start: what this bot is and how to connect the chat."""
    if connected_to:
        names = ", ".join(f"*{esc(n)}*" for n in connected_to)
        text = f"👋 Hi\\! This chat receives the messages of: {names}\\.\n\n"
        text += "To connect it to another workspace, send me `/pair <code>`\\."
    else:
        text = (
            "👋 Hi\\! I am the Letterboxd Mate bot, but this chat is not connected to a "
            "workspace yet\\.\n\n"
            "To connect it, a manager opens the workspace settings, adds a channel under "
            "*Channels* and sends me the code here: `/pair <code>`\\."
        )
    return ChatMessage(text, MARKDOWN, silent=True)


def pair_usage_message() -> ChatMessage:
    return ChatMessage(
        "Please send the code from the workspace settings: `/pair <code>`\\.", MARKDOWN, silent=True
    )


def bad_code_message() -> ChatMessage:
    return ChatMessage(
        "❌ That code is invalid or has expired\\. Create a new one in the workspace settings\\.",
        MARKDOWN,
        silent=True,
    )


def connected_message(workspace_name: str) -> ChatMessage:
    return ChatMessage(
        f"🎬 Connected\\! From now on this chat receives the messages of the workspace "
        f"*{esc(workspace_name)}*\\.",
        MARKDOWN,
    )

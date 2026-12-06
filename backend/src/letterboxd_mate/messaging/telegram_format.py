"""How messages look in Telegram (docs/spec/channels.md#presentation).

Pure functions: a typed message in, the chat messages to send out. The format is the one of the
earlier Telegram bot (letterboxd-followbot), character for character, so changes here are
changes of what users see.
"""

import html
import math
import re
from dataclasses import dataclass

from telegram.helpers import escape_markdown

from ..markup import safe_html
from .types import (
    ActionFailed,
    Activity,
    ActivityFilm,
    CinemaMatch,
    CinemaShowing,
    MessageData,
    NextUnwatched,
    SourceRef,
)

MARKDOWN = "MarkdownV2"
HTML = "HTML"
TEXT_LIMIT = 4096  # Telegram: characters of a text message
REVIEW_LIMIT = 3500  # leaves room for the title and the HTML escaping

LANGUAGES = ("en", "de")
DEFAULT_LANGUAGE = "en"

# The order of a dynamic list as named by the earlier bot (English: "by " + the API's order name).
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
SORT_NAMES_DE = {
    "film_name": "Filmname",
    "release_latest": "Erscheinungsdatum, neueste zuerst",
    "release_earliest": "Erscheinungsdatum, älteste zuerst",
    "rating_high": "Durchschnittsbewertung, beste zuerst",
    "rating_low": "Durchschnittsbewertung, schlechteste zuerst",
    "duration_longest": "Laufzeit, längste zuerst",
    "duration_shortest": "Laufzeit, kürzeste zuerst",
    "popularity": "Am beliebtesten, gesamt",
    "popularity_week": "Am beliebtesten diese Woche",
    "popularity_month": "Am beliebtesten diesen Monat",
    "popularity_year": "Am beliebtesten dieses Jahr",
}
WEEKDAYS = {
    "en": ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"),
    "de": ("Mo", "Di", "Mi", "Do", "Fr", "Sa", "So"),
}
MONTHS = {
    "en": ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"),
    "de": ("Jan", "Feb", "Mär", "Apr", "Mai", "Jun", "Jul", "Aug", "Sep", "Okt", "Nov", "Dez"),
}
HISTOGRAM_CHARS = "　▁▂▃▄▅▆▇█"

# The texts of the messages. Plain text with {placeholders}: `tr` escapes the text around them for
# MarkdownV2 and inserts the values as given (callers pass them escaped).
TEXTS: dict[str, dict[str, str]] = {
    "en": {
        "diary": "📖 {name} added to {his} diary:",
        "review": "📝 {name} reviewed:",
        "watchlist": "⌛ {name} added to {his} watchlist:",
        "like": "❤️ {name} liked:",
        "rating": "⭐ {name} rated:",
        "review.title": "📝 Review:",
        "review.spoiler": "🚨 Spoiler Alert 🚨",
        "ranks.lists": "📂 Appears in tracked lists:",
        "ranks.films": "🎬 Appears in tracked films:",
        "order": "by {order}",
        "failed": "⚠️ The action {action} failed:",
        "action.cinema_program": "Cinema program",
        "action.activity": "Activity",
        "action.track_list": "Track list",
        "action.track_dynamic_list": "Track dynamic list",
        "cinema.intro": "🎟️ A film on {name}'s watchlist is on the cinema program:",
        "cinema.watched": (
            "🎟️ {name} has watched this film{rating} and it is on the cinema program again:"
        ),
        "cinema.new": "🆕",
        "cinema.shows": "{n} showtimes",
        "cinema.show": "1 showtime",
        "cinema.also": "also {days}",
        "today": "today",
        "tomorrow": "tomorrow",
        "in_days": "in {n} days",
        "next": "⏭️ Next for {name} on {source}:",
        "done": "🏁 {name} is done with {source}:",
        "done.list": "No more unwatched films found on this list.",
        "done.dynamic": "No more unwatched films found.",
        "check": "✅ Test message\nThis chat receives the messages of the set {set}.",
        "start.connected": "👋 Hi! This chat receives the messages of: {names}.",
        "start.more": "To connect it to another set, send me {command}.",
        "start.unconnected": (
            "👋 Hi! I am the Letterboxd Mate bot, but this chat is not connected to a set yet."
        ),
        "start.howto": (
            "To connect it, a manager opens the set settings, adds a channel under "
            "{channels} and sends me the code here: {command}."
        ),
        "channels": "Channels",
        "manage": "⚙️ Manage {name}",
        "pair.usage": "Please send the code from the set settings: {command}.",
        "pair.bad": (
            "❌ That code is invalid or has expired. Create a new one in the set settings."
        ),
        "connected": (
            "🎬 Connected! From now on this chat receives the messages of the set {set}."
        ),
    },
    "de": {
        "diary": "📖 {name} hat zu {his} Tagebuch hinzugefügt:",
        "review": "📝 {name} hat eine Kritik geschrieben:",
        "watchlist": "⌛ {name} hat zu {his} Watchlist hinzugefügt:",
        "like": "❤️ {name} hat geliked:",
        "rating": "⭐ {name} hat bewertet:",
        "review.title": "📝 Kritik:",
        "review.spoiler": "🚨 Spoiler-Warnung 🚨",
        "ranks.lists": "📂 Kommt in beobachteten Listen vor:",
        "ranks.films": "🎬 Kommt in beobachteten Filmen vor:",
        "order": "{order}",
        "failed": "⚠️ Die Aktion {action} ist fehlgeschlagen:",
        "action.cinema_program": "Kinoprogramm",
        "action.activity": "Aktivität",
        "action.track_list": "Liste beobachten",
        "action.track_dynamic_list": "Dynamische Liste beobachten",
        "cinema.intro": "🎟️ Ein Film auf der Watchlist von {name} steht im Kinoprogramm:",
        "cinema.watched": (
            "🎟️ {name} hat diesen Film gesehen{rating} und er steht wieder im Kinoprogramm:"
        ),
        "cinema.new": "🆕",
        "cinema.shows": "{n} Vorstellungen",
        "cinema.show": "1 Vorstellung",
        "cinema.also": "auch {days}",
        "today": "heute",
        "tomorrow": "morgen",
        "in_days": "in {n} Tagen",
        "next": "⏭️ Als Nächstes für {name} in {source}:",
        "done": "🏁 {name} hat alle Filme gesehen aus {source}:",
        "done.list": "Keine ungesehenen Filme mehr in dieser Liste gefunden.",
        "done.dynamic": "Keine ungesehenen Filme mehr gefunden.",
        "check": "✅ Testnachricht\nDieser Chat erhält die Nachrichten des Sets {set}.",
        "start.connected": "👋 Hallo! Dieser Chat erhält die Nachrichten von: {names}.",
        "start.more": "Um ihn mit einem weiteren Set zu verbinden, sende mir {command}.",
        "start.unconnected": (
            "👋 Hallo! Ich bin der Letterboxd-Mate-Bot, aber dieser Chat ist noch mit keinem "
            "Set verbunden."
        ),
        "start.howto": (
            "Zum Verbinden öffnet ein Manager die Einstellungen des Sets, fügt unter "
            "{channels} einen Kanal hinzu und sendet mir hier den Code: {command}."
        ),
        "channels": "Kanäle",
        "manage": "⚙️ {name} verwalten",
        "pair.usage": "Bitte sende den Code aus den Einstellungen des Sets: {command}.",
        "pair.bad": (
            "❌ Dieser Code ist ungültig oder abgelaufen. "
            "Erstelle in den Einstellungen des Sets einen neuen."
        ),
        "connected": ("🎬 Verbunden! Ab jetzt erhält dieser Chat die Nachrichten des Sets {set}."),
    },
}

_PLACEHOLDER = re.compile(r"\{(\w+)\}")


def language_for(code: str | None) -> str:
    """The channel language for a Telegram user's `language_code` (any `de-*` is German)."""
    return "de" if (code or "").lower().split("-")[0] == "de" else DEFAULT_LANGUAGE


def tr(lang: str, key: str, **values: str) -> str:
    """The MarkdownV2 text `key` in `lang`: the text is escaped, `values` are inserted as they
    are (so they must be MarkdownV2 already)."""
    parts = _PLACEHOLDER.split(TEXTS[lang][key])
    return "".join(values[p] if i % 2 else esc(p) for i, p in enumerate(parts))


@dataclass(frozen=True)
class ChatMessage:
    """One message in the chat. With `photo_url` it is a photo and `text` its caption."""

    text: str
    parse_mode: str
    silent: bool = False
    photo_url: str | None = None
    no_preview: bool = False  # no link preview under a text message


def esc(text: str) -> str:
    return escape_markdown(text, version=2)


def link(label: str, url: str) -> str:
    """A MarkdownV2 link; inside the URL only `)` and `\\` need escaping."""
    return f"[{label}]({url.replace(chr(92), chr(92) * 2).replace(')', chr(92) + ')')})"


def render(data: MessageData, lang: str = DEFAULT_LANGUAGE) -> list[ChatMessage]:
    if isinstance(data, Activity):
        return activity(data, lang)
    if isinstance(data, NextUnwatched):
        return next_unwatched(data, lang)
    if isinstance(data, CinemaMatch):
        return cinema_match(data, lang)
    if isinstance(data, ActionFailed):
        return action_failed(data, lang)
    raise ValueError(f"No Telegram presentation for message type {data.TYPE!r}")


# --- next unwatched --------------------------------------------------------------------


def _order_name(sort: str | None, lang: str) -> str:
    """The order of a dynamic list, in plain text."""
    names = SORT_NAMES_DE if lang == "de" else SORT_NAMES
    name = names.get(sort or "", (sort or "").replace("_", " ").title())
    return TEXTS[lang]["order"].replace("{order}", name)


def _source_link(source: SourceRef, lang: str) -> str:
    """The linked name of the source: the list, or the order of a dynamic list with its limit."""
    if source.kind == "list":
        return link(esc(source.name or ""), source.url)
    return f"{link(esc(_order_name(source.sort, lang)), source.url)} \\(Top {source.limit}\\)"


def next_unwatched(m: NextUnwatched, lang: str = DEFAULT_LANGUAGE) -> list[ChatMessage]:
    """The intro names the Letterboxd user (a set has several); the film is shown as in
    an activity message, with its rank in front of the title."""
    name = esc(m.user.display_name)
    source = _source_link(m.source, lang)
    if m.film and m.rank:
        caption = tr(lang, "next", name=name, source=source) + "\n"
        caption += f"\\#{esc(str(m.rank))} " + _film_lines(m.film)
        return [ChatMessage(caption, MARKDOWN, photo_url=m.film.poster_url)]
    caption = tr(lang, "done", name=name, source=source) + "\n"
    key = "done.list" if m.source.kind == "list" else "done.dynamic"
    caption += f"_{tr(lang, key)}_"
    return [ChatMessage(caption, MARKDOWN)]


# --- cinema match ----------------------------------------------------------------------


def _day(d, lang: str) -> str:
    """ "Sun, 6 Dec" (German: "So, 6. Dez")."""
    dot = "." if lang == "de" else ""
    return f"{WEEKDAYS[lang][d.weekday()]}, {d.day}{dot} {MONTHS[lang][d.month - 1]}"


def _distance(c: CinemaShowing, when, lang: str) -> str:
    """ "today", "tomorrow" or "in N days": the next showtime counted from when it was found, by
    the calendar of the cinema."""
    days = (c.next_show.date() - when.astimezone(c.next_show.tzinfo).date()).days
    if days < 0:
        return ""
    key = "today" if days == 0 else "tomorrow" if days == 1 else "in_days"
    return " (" + TEXTS[lang][key].replace("{n}", str(days)) + ")"


def _showing_lines(c: CinemaShowing, when, lang: str, mark_new: bool) -> str:
    out = ("🆕 " if mark_new and c.new else "") + "📍 " + link(esc(c.name), c.url)
    out += esc(f" · {c.city}") + "\n"
    first = c.next_show
    out += esc(f"▶ {_day(first, lang)}, {first:%H:%M}{_distance(c, when, lang)}")
    # Further days within a week of the first one, as weekdays.
    later = [d for d in c.dates if 0 < (d - first.date()).days < 7]
    if later:
        days = ", ".join(WEEKDAYS[lang][d.weekday()] for d in later)
        out += esc(" · " + TEXTS[lang]["cinema.also"].replace("{days}", days))
    if c.show_count:
        key = "cinema.show" if c.show_count == 1 else "cinema.shows"
        out += esc(" (" + TEXTS[lang][key].replace("{n}", str(c.show_count)) + ")")
    return out


def cinema_match(m: CinemaMatch, lang: str = DEFAULT_LANGUAGE) -> list[ChatMessage]:
    """The film, like in an activity message, then (silently) the cinemas that show it."""
    if m.source == "watched":
        rating = f" \\({esc(stars(m.rating))}\\)" if m.rating else ""
        intro = tr(lang, "cinema.watched", name=esc(m.user.display_name), rating=rating)
    else:
        intro = tr(lang, "cinema.intro", name=esc(m.user.display_name))
    first = ChatMessage(
        intro + "\n\n" + _film_lines(m.film),
        MARKDOWN,
        photo_url=m.film.poster_url,
        no_preview=True,
    )
    # "new" only tells something if some cinemas were announced before.
    mark_new = any(c.new for c in m.cinemas) and not all(c.new for c in m.cinemas)
    cinemas = "\n\n".join(_showing_lines(c, m.when, lang, mark_new) for c in m.cinemas)
    return [first, ChatMessage(cinemas, MARKDOWN, silent=True, no_preview=True)]


# --- action failed -------------------------------------------------------------------------


def action_failed(m: ActionFailed, lang: str = DEFAULT_LANGUAGE) -> list[ChatMessage]:
    label = tr(lang, f"action.{m.action_type}")
    detail = m.name or (_order_name(m.sort, lang) if m.sort else None)
    if detail:
        label += f": {detail}"
    text = tr(lang, "failed", action=f"*{esc(label)}*") + "\n" + f"_{esc(m.error)}_"
    return [ChatMessage(text, MARKDOWN)]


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


def _his(a: Activity, kind: str, lang: str) -> str:
    """The possessive before "diary"/"watchlist". English: the pronoun the user chose on
    Letterboxd. German derives it from the pronoun's subject (he/she), like the web app."""
    subject = a.pronoun.subject if a.pronoun else None
    if lang == "de":
        feminine = kind == "watchlist"  # das Tagebuch, die Watchlist
        forms = {"he": ("seinem", "seiner"), "she": ("ihrem", "ihrer")}
        return esc(forms.get(subject or "", ("dem", "der"))[feminine])
    return esc((a.pronoun.possessive if a.pronoun else None) or "their")


def _caption(a: Activity, lang: str) -> str:
    name = esc(a.user.display_name)
    match a.kind:
        case "diary":
            return (
                tr(lang, "diary", name=name, his=_his(a, "diary", lang))
                + "\n"
                + _log_lines(a)
                + "\n"
                + _film_lines(a.film)
            )
        case "review":
            return tr(lang, "review", name=name) + "\n" + _log_lines(a) + "\n" + _film_lines(a.film)
        case "watchlist":
            return (
                tr(lang, "watchlist", name=name, his=_his(a, "watchlist", lang))
                + "\n\n"
                + _film_lines(a.film)
            )
        case "like":
            return tr(lang, "like", name=name) + "\n\n" + _film_lines(a.film)
        case "rating":
            stars_line = esc(stars(a.rating)) + "\n" if a.rating is not None else ""
            return tr(lang, "rating", name=name) + "\n" + stars_line + "\n" + _film_lines(a.film)
    raise ValueError(f"Unknown activity kind {a.kind!r}")


def _review(a: Activity, lang: str) -> ChatMessage | None:
    if a.review is None:
        return None
    # The title is HTML: none of its characters need escaping there.
    title = TEXTS[lang]["review.title"]
    markup = a.review.html if a.review.html is not None else html.escape(a.review.text, quote=False)
    # Code cannot sit inside a spoiler in Telegram.
    text = safe_html(markup, limit=REVIEW_LIMIT, allow_code=not a.review.spoilers)
    if a.review.spoilers:
        title += " " + TEXTS[lang]["review.spoiler"]
        text = f"<tg-spoiler>{text}</tg-spoiler>"
    return ChatMessage(f"{title}\n{text}", HTML, silent=True)


def _ranks(a: Activity, lang: str) -> ChatMessage | None:
    lists = [r for r in a.ranks if r.source.kind == "list"]
    films = [r for r in a.ranks if r.source.kind == "dynamic_list"]
    text = ""
    if lists:
        text += tr(lang, "ranks.lists") + "\n"
        text += "".join(esc(f"#{r.rank} {r.source.name}\n") for r in lists)
    if lists and films:
        text += "\n"
    if films:
        text += tr(lang, "ranks.films") + "\n"
        text += "".join(
            esc(f"#{r.rank} {_order_name(r.source.sort, lang)} (Top {r.source.limit})\n")
            for r in films
        )
    return ChatMessage(text, MARKDOWN, silent=True) if text else None


def activity(a: Activity, lang: str = DEFAULT_LANGUAGE) -> list[ChatMessage]:
    out = [ChatMessage(_caption(a, lang), MARKDOWN, photo_url=a.film.poster_url)]
    out += [m for m in (_review(a, lang), _ranks(a, lang)) if m is not None]
    return out


def _code(text: str) -> str:
    return f"`{text}`"


def manage_link(set_name: str, url: str, lang: str) -> str:
    """The line that leads to the set's settings in the web app."""
    return link(tr(lang, "manage", name=esc(set_name)), url)


def check_message(set_name: str, url: str, lang: str = DEFAULT_LANGUAGE) -> ChatMessage:
    text = tr(lang, "check", set=f"*{esc(set_name)}*")
    return ChatMessage(f"{text}\n\n{manage_link(set_name, url, lang)}", MARKDOWN, silent=True)


def start_message(connected_to: list[tuple[str, str]], lang: str = DEFAULT_LANGUAGE) -> ChatMessage:
    """The answer to /start: what this bot is and how to connect the chat. `connected_to`: the
    names and settings URLs of the sets the chat is connected to."""
    command = _code("/pair <code>")
    if connected_to:
        names = ", ".join(link(f"*{esc(n)}*", url) for n, url in connected_to)
        text = tr(lang, "start.connected", names=names) + "\n\n"
        text += tr(lang, "start.more", command=command)
    else:
        text = tr(lang, "start.unconnected") + "\n\n"
        text += tr(lang, "start.howto", channels=f"*{tr(lang, 'channels')}*", command=command)
    return ChatMessage(text, MARKDOWN, silent=True)


def settings_message(
    connected_to: list[tuple[str, str]], lang: str = DEFAULT_LANGUAGE
) -> ChatMessage:
    """The answer to /settings: a link to the settings of each set of the chat."""
    if not connected_to:
        return start_message([], lang)
    text = "\n".join(manage_link(name, url, lang) for name, url in connected_to)
    return ChatMessage(text, MARKDOWN, silent=True)


def pair_usage_message(lang: str = DEFAULT_LANGUAGE) -> ChatMessage:
    return ChatMessage(tr(lang, "pair.usage", command=_code("/pair <code>")), MARKDOWN, silent=True)


def bad_code_message(lang: str = DEFAULT_LANGUAGE) -> ChatMessage:
    return ChatMessage(tr(lang, "pair.bad"), MARKDOWN, silent=True)


def connected_message(set_name: str, url: str, lang: str = DEFAULT_LANGUAGE) -> ChatMessage:
    text = tr(lang, "connected", set=f"*{esc(set_name)}*")
    return ChatMessage(f"{text}\n\n{manage_link(set_name, url, lang)}", MARKDOWN)

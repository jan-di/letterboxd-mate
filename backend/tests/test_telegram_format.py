"""The Telegram presentation (docs/spec/channels.md#presentation) must stay exactly the format
of the earlier bot."""

from datetime import UTC, date, datetime, timedelta, timezone

from letterboxd_mate.messaging import telegram_format as fmt
from letterboxd_mate.messaging.types import (
    Activity,
    ActivityFilm,
    CinemaMatch,
    CinemaShowing,
    NextUnwatched,
    PronounRef,
    RankRef,
    ReviewRef,
    SourceRef,
    UserRef,
)

USER = UserRef(id="U1", username="ann", display_name="Ann_B")
LIST = SourceRef(kind="list", name="Top 250 (new)", url="https://boxd.it/L1")
DYNAMIC = SourceRef(
    kind="dynamic_list",
    sort="popularity_week",
    limit=100,
    url="https://letterboxd.com/films/popular/this/week",
)
FILM = ActivityFilm(
    id="F1",
    name="Heat",
    year=1995,
    poster_url="https://img/heat.jpg",
    url="https://boxd.it/F1",
    directors=["Michael Mann", "Someone Else"],
    rating=4.2345,
    watches=1234567,
    likes=999,
    reviews=12345,
    histogram=[0, 1, 2, 4, 8, 16, 32, 64, 128, 64],
)


def activity(kind="diary", **kw) -> Activity:
    return Activity(
        kind=kind,
        when=datetime(2026, 1, 1, tzinfo=UTC),
        user=USER,
        pronoun=PronounRef(subject="she", possessive="her"),
        film=FILM,
        **kw,
    )


FILM_LINES = (
    "[Heat](https://boxd.it/F1) \\(1995\\)\n"
    "Michael Mann \\+1\n"
    "\\[　▁▁▁▁▁▂▄█▄\\] 4\\.2\n"
    "👁️ 1\\.2M ❤️ 999 🗒️ 12\\.3K\n"
)


def test_diary_with_everything():
    a = activity(
        rating=3.5,
        liked=True,
        rewatch=True,
        tags=["noir", "heist"],
        review=ReviewRef(text="Great <b>film</b> & more"),
        ranks=[RankRef(source=LIST, rank=3), RankRef(source=DYNAMIC, rank=12)],
    )
    photo, review, ranks = fmt.activity(a)
    assert photo.photo_url == "https://img/heat.jpg" and not photo.silent
    assert photo.parse_mode == "MarkdownV2"
    assert photo.text == (
        "📖 Ann\\_B added to her diary:\n★★★½ ❤️ 🔄 📝\n\\#noir \\#heist\n\n" + FILM_LINES
    )
    assert review.parse_mode == "HTML" and review.silent
    assert review.text == "📝 Review:\nGreat &lt;b&gt;film&lt;/b&gt; &amp; more"
    assert ranks.parse_mode == "MarkdownV2" and ranks.silent
    assert ranks.text == (
        "📂 Appears in tracked lists:\n"
        "\\#3 Top 250 \\(new\\)\n"
        "\n"
        "🎬 Appears in tracked films:\n"
        "\\#12 by Film Popularity This Week \\(Top 100\\)\n"
    )


def test_review_keeps_safe_formatting():
    review = ReviewRef(
        text="Great film. See it!",
        html='Great <b>film</b>. <a href="https://boxd.it/x">See</a> it!<br>Twice',
    )
    (_, m) = fmt.activity(activity("review", review=review))
    assert m.text == (
        '📝 Review:\nGreat <b>film</b>. <a href="https://boxd.it/x">See</a> it!\nTwice'
    )


def test_review_spoiler_hides_the_formatted_text_and_drops_code():
    review = ReviewRef(text="x", html="Dies <i>badly</i> <code>x</code>", spoilers=True)
    (_, m) = fmt.activity(activity("review", review=review))
    assert m.text == "📝 Review: 🚨 Spoiler Alert 🚨\n<tg-spoiler>Dies <i>badly</i> x</tg-spoiler>"


def test_review_spoiler():
    (_, review) = fmt.activity(activity("review", review=ReviewRef(text="Dies", spoilers=True)))
    assert review.text == "📝 Review: 🚨 Spoiler Alert 🚨\n<tg-spoiler>Dies</tg-spoiler>"


def test_review_is_shortened():
    (_, review) = fmt.activity(activity("review", review=ReviewRef(text="x" * 9000)))
    assert len(review.text) < fmt.TEXT_LIMIT


def test_review_caption_and_empty_details():
    (m,) = fmt.activity(activity("review"))
    assert m.text == "📝 Ann\\_B reviewed:\n\n\n" + FILM_LINES


def test_watchlist_like_rating():
    (m,) = fmt.activity(activity("watchlist"))
    assert m.text == "⌛ Ann\\_B added to her watchlist:\n\n" + FILM_LINES
    (m,) = fmt.activity(activity("like"))
    assert m.text == "❤️ Ann\\_B liked:\n\n" + FILM_LINES
    (m,) = fmt.activity(activity("rating", rating=4.0))
    assert m.text == "⭐ Ann\\_B rated:\n★★★★\n\n" + FILM_LINES


def test_pronoun_fallback_and_unknown_statistics():
    film = ActivityFilm(id="F2", name="X", url="https://boxd.it/F2")
    a = Activity(kind="watchlist", when=datetime.now(UTC), user=USER, film=film)
    (m,) = fmt.activity(a)
    assert m.photo_url is None
    assert m.text == "⌛ Ann\\_B added to their watchlist:\n\n[X](https://boxd.it/F2)\n"


def test_no_ratings_histogram_is_blank():
    assert fmt.histogram([0] * 10) == "[" + "　" * 10 + "]"


def test_abbreviate():
    assert [fmt.abbreviate(n) for n in (5, 999, 1000, 1500, 12345, 2_500_000)] == [
        "5",
        "999",
        "1.0K",
        "1.5K",
        "12.3K",
        "2.5M",
    ]


def test_next_unwatched_list():
    film = FILM.model_copy(update={"poster_url": "https://img/h.jpg"})
    (m,) = fmt.next_unwatched(NextUnwatched(user=USER, source=LIST, film=film, rank=7))
    assert m.photo_url == "https://img/h.jpg" and not m.silent
    assert m.text == (
        "⏭️ Next for Ann\\_B on [Top 250 \\(new\\)](https://boxd.it/L1):\n\\#7 " + FILM_LINES
    )


def test_next_unwatched_films_and_done():
    film = ActivityFilm(id="F1", name="Heat", url="https://boxd.it/F1")
    (m,) = fmt.next_unwatched(NextUnwatched(user=USER, source=DYNAMIC, film=film, rank=2))
    assert m.text == (
        "⏭️ Next for Ann\\_B on [by Film Popularity This Week]"
        "(https://letterboxd.com/films/popular/this/week) \\(Top 100\\):\n"
        "\\#2 [Heat](https://boxd.it/F1)\n"
    )
    (m,) = fmt.next_unwatched(NextUnwatched(user=USER, source=LIST))
    assert m.photo_url is None
    assert m.text == (
        "🏁 Ann\\_B is done with [Top 250 \\(new\\)](https://boxd.it/L1):\n"
        "_No more unwatched films found on this list\\._"
    )
    (m,) = fmt.next_unwatched(NextUnwatched(user=USER, source=DYNAMIC))
    assert m.text.endswith(":\n_No more unwatched films found\\._")
    assert m.text.startswith("🏁 Ann\\_B is done with [by Film Popularity This Week]")


def test_url_with_parenthesis_is_escaped():
    assert fmt.link("x", "https://a/b_(c)") == "[x](https://a/b_(c\\))"


def test_german_activity():
    a = activity(
        review=ReviewRef(text="Toll", spoilers=True),
        ranks=[RankRef(source=LIST, rank=3), RankRef(source=DYNAMIC, rank=12)],
    )
    photo, review, ranks = fmt.activity(a, "de")
    assert photo.text.startswith("📖 Ann\\_B hat zu ihrem Tagebuch hinzugefügt:\n")
    assert review.text == "📝 Kritik: 🚨 Spoiler-Warnung 🚨\n<tg-spoiler>Toll</tg-spoiler>"
    assert ranks.text == (
        "📂 Kommt in beobachteten Listen vor:\n"
        "\\#3 Top 250 \\(new\\)\n"
        "\n"
        "🎬 Kommt in beobachteten Filmen vor:\n"
        "\\#12 Am beliebtesten diese Woche \\(Top 100\\)\n"
    )


def test_german_possessive_follows_the_pronoun_subject():
    def text(kind, pronoun):
        a = activity(kind).model_copy(update={"pronoun": pronoun})
        return fmt.activity(a, "de")[0].text.splitlines()[0]

    assert "zu seinem Tagebuch" in text("diary", PronounRef(subject="he", possessive="his"))
    assert "zu seiner Watchlist" in text("watchlist", PronounRef(subject="he", possessive="his"))
    assert "zu dem Tagebuch" in text("diary", None)
    assert "zu der Watchlist" in text("watchlist", PronounRef(subject="they", possessive="their"))


def test_german_next_unwatched():
    m = NextUnwatched(user=USER, source=DYNAMIC, film=FILM, rank=2)
    (photo,) = fmt.next_unwatched(m, "de")
    assert photo.text.startswith(
        "⏭️ Als Nächstes für Ann\\_B in "
        "[Am beliebtesten diese Woche](https://letterboxd.com/films/popular/this/week) "
        "\\(Top 100\\):\n\\#2 "
    )
    (done,) = fmt.next_unwatched(NextUnwatched(user=USER, source=LIST), "de")
    assert done.text.endswith(
        "aus [Top 250 \\(new\\)](https://boxd.it/L1):\n"
        "_Keine ungesehenen Filme mehr in dieser Liste gefunden\\._"
    )


def test_both_languages_have_the_same_texts():
    assert fmt.TEXTS["en"].keys() == fmt.TEXTS["de"].keys()
    assert fmt.SORT_NAMES.keys() == fmt.SORT_NAMES_DE.keys()


def test_language_for_telegram_language_codes():
    assert [fmt.language_for(c) for c in ("de", "de-AT", "DE", "en", "fr", "", None)] == [
        "de",
        "de",
        "de",
        "en",
        "en",
        "en",
        "en",
    ]


# --- cinema match ------------------------------------------------------------------------

CET = timezone(timedelta(hours=1))


def showing(name, next_show, dates, **kw) -> CinemaShowing:
    return CinemaShowing(
        name=name, city="Berlin", url=f"https://kino/{name}", next_show=next_show, dates=dates, **kw
    )


def cinema_match(*cinemas) -> CinemaMatch:
    return CinemaMatch(
        when=datetime(2026, 12, 6, 9, 0, tzinfo=UTC), user=USER, film=FILM, cinemas=list(cinemas)
    )


def test_cinema_match_is_the_film_and_then_a_silent_list_of_cinemas():
    m = cinema_match(
        showing(
            "Babylon",
            datetime(2026, 12, 6, 19, 30, tzinfo=CET),
            [date(2026, 12, 6), date(2026, 12, 8), date(2026, 12, 20)],
            show_count=12,
        )
    )
    first, second = fmt.render(m)
    assert first.photo_url == "https://img/heat.jpg" and not first.silent
    assert (
        first.text == "🎟️ A film on Ann\\_B's watchlist is on the cinema program:\n\n" + FILM_LINES
    )
    assert second.silent and second.photo_url is None
    assert second.text == (
        "📍 [Babylon](https://kino/Babylon) · Berlin\n"
        # only days within a week of the first one are named
        "▶ Sun, 6 Dec, 19:30 \\(today\\) · also Tue \\(12 showtimes\\)"
    )


def test_cinema_match_of_a_watched_film_names_the_rating():
    m = cinema_match(
        showing("Babylon", datetime(2026, 12, 6, 19, 30, tzinfo=CET), [date(2026, 12, 6)])
    )
    m.source, m.rating = "watched", 4.5
    assert fmt.render(m)[0].text.startswith(
        "🎟️ Ann\\_B has watched this film \\(★★★★½\\) and it is on the cinema program again:\n\n"
    )
    m.rating = None
    assert "film and it is" in fmt.render(m)[0].text
    assert "watched" in fmt.render(m, "de")[0].text or "gesehen" in fmt.render(m, "de")[0].text


def test_cinema_match_counts_days_in_the_cinemas_calendar_and_marks_new_cinemas():
    # 00:30 on the 7th in Berlin is still the 6th in UTC: the message was written at 23:45 UTC
    m = CinemaMatch(
        when=datetime(2026, 12, 6, 23, 45, tzinfo=UTC),
        user=USER,
        film=FILM,
        cinemas=[
            showing("A", datetime(2026, 12, 7, 20, 0, tzinfo=CET), [date(2026, 12, 7)], new=True),
            showing("B", datetime(2026, 12, 9, 20, 0, tzinfo=CET), [date(2026, 12, 9)]),
        ],
    )
    _, cinemas = fmt.render(m, "de")
    a, b = cinemas.text.split("\n\n")
    assert a.startswith("🆕 📍") and "Mo, 7\\. Dez, 20:00 \\(heute\\)" in a  # Berlin is on the 7th
    assert not b.startswith("🆕") and "\\(in 2 Tagen\\)" in b


def test_cinema_match_marks_nothing_new_if_all_are():
    m = cinema_match(
        showing("A", datetime(2026, 12, 7, 20, 0, tzinfo=CET), [date(2026, 12, 7)], new=True)
    )
    assert "🆕" not in fmt.render(m)[1].text
    assert "morgen" in fmt.render(m, "de")[1].text


def test_cinema_messages_have_no_link_preview_and_count_showtimes():
    m = cinema_match(
        showing("A", datetime(2026, 12, 7, 20, 0, tzinfo=CET), [date(2026, 12, 7)], show_count=1)
    )
    first, second = fmt.render(m)
    assert first.no_preview and second.no_preview
    assert "\\(1 showtime\\)" in second.text
    assert "\\(1 Vorstellung\\)" in fmt.render(m, "de")[1].text


def test_test_messages_get_a_line_above_the_first_chat_message_only():
    parts = [fmt.ChatMessage("a", "MarkdownV2"), fmt.ChatMessage("b", "MarkdownV2")]
    en, de = fmt.mark_test(parts, "en"), fmt.mark_test(parts, "de")
    assert en[0].text == "🧪 Test run: not new activity\na" and en[1].text == "b"
    assert all(m.silent for m in en + de)  # no notification
    assert de[0].text.startswith("🧪 Testlauf") and de[0].text.endswith("\na")


def test_done_message_has_no_link_preview():
    m = NextUnwatched(
        user=UserRef(id="u", username="u", display_name="U"),
        source=SourceRef(kind="dynamic_list", sort="popularity", limit=100, url="https://x.test/"),
    )
    (part,) = fmt.next_unwatched(m, "de")
    assert part.no_preview

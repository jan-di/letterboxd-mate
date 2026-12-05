"""The Telegram presentation (docs/spec/channels.md#presentation) must stay exactly the format
of the earlier bot."""

from datetime import UTC, datetime

from letterboxd_mate.messaging import telegram_format as fmt
from letterboxd_mate.messaging.types import (
    Activity,
    ActivityFilm,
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


def test_action_failed():
    from letterboxd_mate.messaging.types import ActionFailed

    m = ActionFailed(action_type="track_list", name="Top_films", error="Not found.")
    (en,) = fmt.render(m)
    assert en.text == "⚠️ The action *Track list: Top\\_films* failed:\n_Not found\\._"
    (de,) = fmt.render(m, "de")
    assert "Die Aktion" in de.text

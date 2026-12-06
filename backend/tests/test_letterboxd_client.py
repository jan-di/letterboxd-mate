from datetime import UTC, datetime

import httpx
import pytest

from letterboxd_mate.letterboxd import (
    AuthFailed,
    LetterboxdClient,
    NotFound,
    RateLimited,
    Unavailable,
)

MEMBER = {
    "id": "3LcTz",
    "username": "alice",
    "displayName": "Alice A",
    "avatar": {
        "sizes": [
            {"width": 300, "height": 300, "url": "https://img/300.jpg"},
            {"width": 48, "height": 48, "url": "https://img/48.jpg"},
            {"width": 144, "height": 144, "url": "https://img/144.jpg"},
        ]
    },
}


def make_client(handler) -> tuple[LetterboxdClient, list[httpx.Request]]:
    seen: list[httpx.Request] = []

    def wrapped(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.url.path.endswith("/auth/token"):
            return httpx.Response(200, json={"access_token": "tok", "expires_in": 3600})
        return handler(request)

    http = httpx.AsyncClient(transport=httpx.MockTransport(wrapped))
    return LetterboxdClient("id", "secret", http=http), seen


async def test_get_member_authenticates_once_and_parses_avatar():
    client, seen = make_client(lambda r: httpx.Response(200, json=MEMBER))
    m = await client.get_member("3LcTz")
    await client.get_member("3LcTz")
    assert (m.id, m.username, m.display_name) == ("3LcTz", "alice", "Alice A")
    assert m.avatar_url == "https://img/144.jpg"  # smallest size >= 96px
    tokens = [r for r in seen if r.url.path.endswith("/auth/token")]
    assert len(tokens) == 1
    assert b"grant_type=client_credentials" in tokens[0].content
    assert seen[-1].headers["authorization"] == "Bearer tok"


async def test_member_without_avatar():
    client, _ = make_client(lambda r: httpx.Response(200, json={**MEMBER, "avatar": None}))
    assert (await client.get_member("3LcTz")).avatar_url is None


async def test_search_returns_only_members():
    body = {
        "items": [
            {"type": "MemberSearchItem", "score": 2, "member": MEMBER},
            {"type": "FilmSearchItem", "score": 1, "film": {"id": "x"}},
        ]
    }

    def handler(r: httpx.Request) -> httpx.Response:
        assert r.url.params["input"] == "ali"
        assert r.url.params["include"] == "MemberSearchItem"
        return httpx.Response(200, json=body)

    client, _ = make_client(handler)
    assert [m.id for m in await client.search_members("ali")] == ["3LcTz"]


@pytest.mark.parametrize(
    ("status", "error"), [(404, NotFound), (429, RateLimited), (500, Unavailable)]
)
async def test_errors_are_mapped(status, error):
    client, _ = make_client(lambda r: httpx.Response(status))
    with pytest.raises(error):
        await client.get_member("x")


async def test_stale_token_is_renewed_once():
    calls = []

    def handler(r: httpx.Request) -> httpx.Response:
        calls.append(r)
        return httpx.Response(401) if len(calls) == 1 else httpx.Response(200, json=MEMBER)

    client, seen = make_client(handler)
    assert (await client.get_member("3LcTz")).id == "3LcTz"
    assert len([r for r in seen if r.url.path.endswith("/auth/token")]) == 2


async def test_bad_credentials():
    http = httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(401)))
    with pytest.raises(AuthFailed):
        await LetterboxdClient("id", "bad", http=http).get_member("x")


async def test_unexpected_shape_is_unavailable():
    client, _ = make_client(lambda r: httpx.Response(200, json={"nope": 1}))
    with pytest.raises(Unavailable):
        await client.get_member("x")


async def test_member_id_for_username_needs_exact_match():
    body = {
        "items": [
            {"type": "MemberSearchItem", "member": {**MEMBER, "id": "x1", "username": "alice2"}},
            {"type": "MemberSearchItem", "member": {**MEMBER, "id": "x2", "username": "Alice"}},
        ]
    }
    client, _ = make_client(lambda r: httpx.Response(200, json=body))
    assert await client.member_id_for_username("alice") == "x2"
    with pytest.raises(NotFound):
        await client.member_id_for_username("alic")
    with pytest.raises(NotFound):
        await client.member_id_for_username("../etc")


LIST = {"id": "abc12", "name": "Top 10", "filmCount": 10, "owner": MEMBER}


async def test_get_list_and_search_lists():
    def handler(r: httpx.Request) -> httpx.Response:
        if r.url.path.endswith("/list/abc12"):
            return httpx.Response(200, json=LIST)
        if r.url.path.endswith("/list/nope"):
            return httpx.Response(404)
        return httpx.Response(
            200,
            json={
                "items": [
                    {"type": "ListSearchItem", "score": 1, "list": LIST},
                    {"type": "MemberSearchItem", "member": MEMBER},
                ]
            },
        )

    client, seen = make_client(handler)
    got = await client.get_list("abc12")
    assert (got.id, got.name, got.film_count, got.owner.username) == (
        "abc12",
        "Top 10",
        10,
        "alice",
    )
    with pytest.raises(NotFound):
        await client.get_list("nope")
    found = await client.search_lists("top")
    assert [x.id for x in found] == ["abc12"]
    assert seen[-1].url.params["include"] == "ListSearchItem"


def film(i: str, name: str = "Film") -> dict:
    return {
        "id": i,
        "name": name,
        "releaseYear": 1999,
        "poster": {
            "sizes": [
                {"width": 70, "height": 105, "url": "https://img/70.jpg"},
                {"width": 500, "height": 750, "url": "https://img/500.jpg"},
            ]
        },
    }


async def test_get_film_keeps_largest_poster_and_builds_link():
    client, _ = make_client(lambda r: httpx.Response(200, json=film("f1", "Heat")))
    f = await client.get_film("f1")
    assert (f.name, f.release_year, f.poster_url) == ("Heat", 1999, "https://img/500.jpg")
    assert f.url == "https://boxd.it/f1"


async def test_list_version_is_kept_as_text():
    body = {"id": "l1", "name": "L", "filmCount": 3, "version": 7, "owner": MEMBER}
    client, _ = make_client(lambda r: httpx.Response(200, json=body))
    assert (await client.get_list("l1")).version == "7"


async def test_list_films_follows_cursor_and_filters_unwatched():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path.endswith("/list/l1/entries")
        q = request.url.params
        assert q["member"] == "m1" and q["memberRelationship"] == "NotWatched"
        if "cursor" not in q:
            return httpx.Response(
                200, json={"next": "c2", "items": [{"film": film("a")}, {"film": film("b")}]}
            )
        return httpx.Response(200, json={"items": [{"film": film("c")}]})

    client, seen = make_client(handler)
    films = await client.list_films("l1", unwatched_by="m1")
    assert [f.id for f in films] == ["a", "b", "c"]
    assert seen[-1].url.params["cursor"] == "c2"


async def test_films_stops_at_limit_and_asks_only_for_what_is_missing():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.params["sort"] == "FilmPopularity"
        n = int(request.url.params["perPage"])
        return httpx.Response(
            200, json={"next": "more", "items": [film(f"f{i}") for i in range(n)]}
        )

    client, seen = make_client(handler)
    films = await client.films("FilmPopularity", limit=150)
    assert len(films) == 150
    pages = [r for r in seen if r.url.path.endswith("/films")]
    assert [r.url.params["perPage"] for r in pages] == ["100", "50"]


async def test_first_unwatched_of_films_uses_one_item():
    client, seen = make_client(lambda r: httpx.Response(200, json={"items": [film("x")]}))
    assert [f.id for f in await client.films("FilmName", unwatched_by="m1", limit=1)] == ["x"]
    assert seen[-1].url.params["perPage"] == "1"


def activity(kind: str, when: str, **extra) -> dict:
    return {"type": kind, "whenCreated": when, "member": MEMBER, **extra}


async def test_member_activity_stops_at_since_and_asks_for_own_supported_types():
    pages = {
        None: {
            "next": "c2",
            "items": [
                activity("FilmLikeActivity", "2026-01-03T10:00:00Z", film=film("a")),
                activity("WatchlistActivity", "2026-01-02T10:00:00Z", film=film("b")),
            ],
        },
        "c2": {
            "items": [
                activity("FilmRatingActivity", "2026-01-01T10:00:00Z", film=film("c"), rating=4.5),
                activity("FilmLikeActivity", "2025-12-31T10:00:00Z", film=film("d")),
            ]
        },
    }

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path.endswith("/member/m1/activity")
        assert request.url.params["where"] == "OwnActivity"
        assert request.url.params.get_list("include")[0] == "DiaryEntryActivity"
        return httpx.Response(200, json=pages[request.url.params.get("cursor")])

    client, _ = make_client(handler)
    since = datetime(2026, 1, 1, 10, tzinfo=UTC)
    items = await client.member_activity("m1", since=since)
    assert [i.film.id for i in items] == ["a", "b", "c"]  # "c" is exactly at `since`
    assert items[2].rating == 4.5


async def test_member_activity_parses_log_entries_and_plain_text_review():
    entry = {
        "film": {**film("f", "Heat"), "directors": [{"name": "Michael Mann"}, {"name": "X"}]},
        "rating": 4.0,
        "like": True,
        "diaryDetails": {"rewatch": True},
        "review": {
            "text": "<p>Great &amp; <b>tense</b>.</p><p>See it<br />twice</p>",
            "containsSpoilers": True,
        },
        "tags2": [{"displayTag": "Noir"}],
    }
    body = {"items": [activity("DiaryEntryActivity", "2026-01-01T10:00:00Z", diaryEntry=entry)]}
    client, _ = make_client(lambda r: httpx.Response(200, json=body))
    (item,) = await client.member_activity("m1")
    log = item.diary_entry
    assert log is not None
    assert [d.name for d in log.film.directors] == ["Michael Mann", "X"]
    assert (log.rating, log.like, log.diary_details.rewatch) == (4.0, True, True)
    assert log.review.text == "Great & tense.\nSee it\ntwice"
    assert log.review.html == "Great &amp; <b>tense</b>.\n\nSee it\ntwice"
    assert log.review.contains_spoilers is True
    assert [t.display_tag for t in log.tags] == ["Noir"]


async def test_film_statistics():
    body = {
        "rating": 3.9,
        "counts": {"watches": 1200, "likes": 300, "reviews": 40, "lists": 5},
        "ratingsHistogram": [{"rating": 0.5, "count": 3}, {"rating": 1.0, "count": 9}],
    }
    client, _ = make_client(lambda r: httpx.Response(200, json=body))
    stats = await client.film_statistics("f")
    assert (stats.rating, stats.counts.watches, stats.counts.reviews) == (3.9, 1200, 40)
    assert [b.count for b in stats.histogram] == [3, 9]


async def test_search_films_reads_titles_directors_and_alternative_names():
    film = {
        "id": "f1",
        "name": "The Godfather",
        "originalName": None,
        "alternativeNames": ["Der Pate"],
        "releaseYear": 1972,
        "runTime": 175,
        "directors": [{"name": "Francis Ford Coppola", "id": "x"}],
    }
    body = {
        "items": [
            {"type": "FilmSearchItem", "score": 9, "film": film},
            {"type": "MemberSearchItem", "score": 1, "member": MEMBER},
        ]
    }

    def handler(r: httpx.Request) -> httpx.Response:
        assert r.url.path.endswith("/search")
        assert r.url.params["input"] == "Der Pate" and r.url.params["include"] == "FilmSearchItem"
        return httpx.Response(200, json=body)

    client, _ = make_client(handler)
    [f] = await client.search_films("Der Pate")
    assert (f.id, f.release_year, f.run_time, f.alternative_names) == (
        "f1",
        1972,
        175,
        ["Der Pate"],
    )
    assert f.directors[0].name == "Francis Ford Coppola"


async def test_watchlist_reads_all_pages():
    pages = {
        None: {"next": "c2", "items": [{"id": "a", "name": "A"}]},
        "c2": {"items": [{"id": "b", "name": "B"}]},
    }

    def handler(r: httpx.Request) -> httpx.Response:
        assert r.url.path.endswith("/films")
        assert r.url.params["member"] == "m1"
        assert r.url.params["memberRelationship"] == "InWatchlist"
        return httpx.Response(200, json=pages[r.url.params.get("cursor")])

    client, _ = make_client(handler)
    assert [f.id for f in await client.watchlist("m1")] == ["a", "b"]


async def test_watched_reads_all_pages_with_the_members_rating():
    pages = {
        None: {
            "next": "c2",
            "items": [
                {
                    "id": "a",
                    "name": "A",
                    "relationships": [{"member": {"id": "m1"}, "relationship": {"rating": 4.5}}],
                }
            ],
        },
        "c2": {"items": [{"id": "b", "name": "B"}]},  # watched, not rated
    }

    def handler(r: httpx.Request) -> httpx.Response:
        assert r.url.params["member"] == "m1" and r.url.params["memberRelationship"] == "Watched"
        return httpx.Response(200, json=pages[r.url.params.get("cursor")])

    client, _ = make_client(handler)
    assert [(w.film.id, w.rating) for w in await client.watched("m1")] == [("a", 4.5), ("b", None)]

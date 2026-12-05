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

import json

import httpx
import pytest

from letterboxd_mate.kinoheld import (
    InvalidRequest,
    KinoheldClient,
    Location,
    RateLimited,
    Unavailable,
)

BERLIN = Location(latitude=52.52, longitude=13.405)


def cinema(id_, name, distance=None, **extra):
    """Shape as observed from https://next-live.kinoheld.de/graphql (extra fields are ignored)."""
    return {
        "id": id_,
        "name": name,
        "street": "Rosa-Luxemburg-Straße 30",
        "postcode": {"postcode": "10178"},
        "city": {"name": "Berlin"},
        "latitude": 52.5,
        "longitude": 13.4,
        "distance": distance,
        "isClosed": False,
        "isHidden": False,
        "heroImage": {"isFallback": True, "url": "https://img/fallback.jpg"},
        "thumbnailImage": None,
        "somethingNew": 1,
        **extra,
    }


def page(*cinemas, more=False):
    return {"data": {"cinemas": {"paginatorInfo": {"hasMorePages": more}, "data": list(cinemas)}}}


def make_client(handler) -> tuple[KinoheldClient, list[dict]]:
    seen: list[dict] = []

    def wrapped(request: httpx.Request) -> httpx.Response:
        seen.append(json.loads(request.content))
        return handler(request)

    http = httpx.AsyncClient(transport=httpx.MockTransport(wrapped))
    return KinoheldClient(http=http, url="https://kino.test/graphql", min_interval=0), seen


async def test_name_search_parses_and_sends_variables():
    client, seen = make_client(lambda r: httpx.Response(200, json=page(cinema("670", "Babylon"))))
    [c] = await client.search_cinemas("Babylon")
    assert (c.id, c.name, c.street, c.postcode, c.city) == (
        "670",
        "Babylon",
        "Rosa-Luxemburg-Straße 30",
        "10178",
        "Berlin",
    )
    assert seen[0]["variables"] == {"search": "Babylon", "first": 100, "page": 1}
    assert len(seen) == 1  # a name search reads a single page


async def test_proximity_filters_to_radius_sorts_and_skips_closed_pages_through():
    pages = {
        1: page(
            cinema("1", "Far", 16.5),
            cinema("2", "Near", 0.6),
            cinema("3", "Shut", 1.0, isClosed=True),
            cinema("4", "NoDistance", None),
            more=True,
        ),
        2: page(cinema("5", "Mid", 4.0), cinema("6", "Hidden", 2.0, isHidden=True)),
    }
    client, seen = make_client(
        lambda r: httpx.Response(200, json=pages[json.loads(r.content)["variables"]["page"]])
    )
    result = await client.search_cinemas(None, location=BERLIN, radius_km=15)
    assert [c.id for c in result] == ["2", "5"]
    assert seen[0]["variables"]["proximity"] == {
        "location": {"latitude": 52.52, "longitude": 13.405},
        "distance": 15,
    }
    assert len(seen) == 2


async def test_search_needs_name_or_location_and_minimum_radius():
    client, seen = make_client(lambda r: httpx.Response(200, json=page()))
    with pytest.raises(InvalidRequest):
        await client.search_cinemas(None)
    with pytest.raises(InvalidRequest):
        await client.search_cinemas(None, location=BERLIN, radius_km=10)
    assert seen == []


async def test_get_cinemas_by_ids():
    client, seen = make_client(lambda r: httpx.Response(200, json=page(cinema("670", "Babylon"))))
    assert [c.id for c in await client.get_cinemas(["670", "999"])] == ["670"]
    assert seen[0]["variables"]["ids"] == ["670", "999"]


async def test_search_places():
    body = {
        "data": {
            "cities": {
                "data": [{"id": "1149", "name": "Berlin", "latitude": 52.5, "longitude": 13.4}]
            }
        }
    }
    client, seen = make_client(lambda r: httpx.Response(200, json=body))
    [p] = await client.search_places("10115")
    assert (p.id, p.name, p.latitude, p.longitude) == ("1149", "Berlin", 52.5, 13.4)
    assert seen[0]["variables"] == {"search": "10115", "first": 8}


async def test_graphql_validation_error_is_invalid_request():
    err = {
        "errors": [{"message": "x", "extensions": {"validation": {"proximity.distance": ["y"]}}}]
    }
    client, _ = make_client(lambda r: httpx.Response(200, json=err))
    with pytest.raises(InvalidRequest):
        await client.search_cinemas("x")


async def test_other_graphql_errors_and_http_errors():
    for response in (
        httpx.Response(200, json={"errors": [{"message": "boom"}]}),
        httpx.Response(502, text="bad gateway"),
        httpx.Response(200, text="<html>"),
        httpx.Response(200, json=[]),
    ):
        client, _ = make_client(lambda r, response=response: response)
        with pytest.raises(Unavailable):
            await client.search_cinemas("x")


async def test_changed_shape_fails_at_the_boundary():
    broken = cinema("1", "X")
    del broken["street"]
    client, _ = make_client(lambda r: httpx.Response(200, json=page(broken)))
    with pytest.raises(Unavailable):
        await client.search_cinemas("x")


async def test_rate_limited_and_unreachable():
    client, _ = make_client(lambda r: httpx.Response(429, headers={"retry-after": "7"}))
    with pytest.raises(RateLimited) as e:
        await client.search_cinemas("x")
    assert e.value.retry_after == 7

    def down(request):
        raise httpx.ConnectError("secret detail")

    client, _ = make_client(down)
    with pytest.raises(Unavailable) as e2:
        await client.search_cinemas("x")
    assert "secret" not in str(e2.value)


async def test_image_prefers_thumbnail_then_hero_and_ignores_fallbacks():
    real = lambda u: {"isFallback": False, "url": u}  # noqa: E731
    fallback = {"isFallback": True, "url": "https://img/fallback.jpg"}
    cases = [
        ({"thumbnailImage": real("t"), "heroImage": real("h")}, "t"),
        ({"thumbnailImage": None, "heroImage": real("h")}, "h"),
        ({"thumbnailImage": fallback, "heroImage": real("h")}, "h"),
        ({"thumbnailImage": None, "heroImage": fallback}, None),
        ({"thumbnailImage": None, "heroImage": None}, None),
    ]
    for images, expected in cases:
        client, seen = make_client(
            lambda r, images=images: httpx.Response(200, json=page(cinema("1", "X", **images)))
        )
        [c] = await client.search_cinemas("x")
        assert c.image_url == expected, images
    assert 'url(params: {width: 160, height: 160, fit: "crop"})' in seen[0]["query"]

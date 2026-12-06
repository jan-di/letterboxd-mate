from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from sqlalchemy import select
from test_admin_api import admin_login
from test_sets_api import add_member, login, make_set

from letterboxd_mate.kinoheld import Cinema, InvalidRequest, Place, RateLimited, Unavailable
from letterboxd_mate.models import KinoheldCinema


def cinema(id_="670", name="Babylon", city="Berlin", distance=None) -> Cinema:
    return Cinema.model_validate(
        {
            "id": id_,
            "name": name,
            "street": "Rosa-Luxemburg-Straße 30",
            "postcode": {"postcode": "10178"},
            "city": {"name": city},
            "latitude": 52.5,
            "longitude": 13.4,
            "distance": distance,
            "isClosed": False,
            "isHidden": False,
            "thumbnailImage": {"isFallback": False, "url": f"https://img/{id_}.png"},
        }
    )


class FakeKinoheld:
    def __init__(self, *cinemas: Cinema):
        self.cinemas = {c.id: c for c in cinemas}
        self.calls: list[tuple] = []
        self.error: Exception | None = None

    async def aclose(self):
        pass

    async def search_cinemas(self, query=None, *, location=None, radius_km=15, limit=30):
        self.calls.append(("search", query, location, radius_km))
        if self.error:
            raise self.error
        return [c for c in self.cinemas.values() if not query or query.lower() in c.name.lower()]

    async def get_cinemas(self, ids):
        self.calls.append(("get", tuple(ids)))
        if self.error:
            raise self.error
        return [self.cinemas[i] for i in ids if i in self.cinemas]

    async def search_places(self, query, limit=8):
        self.calls.append(("places", query))
        if self.error:
            raise self.error
        return [Place(id="1149", name="Berlin", latitude=52.5, longitude=13.4)]


@pytest.fixture
def fake(app):
    fake = FakeKinoheld(
        cinema(), cinema("60", "Babylon Kino"), cinema("59", "Zoo Palast", distance=2.34)
    )
    app.state.kinoheld = fake
    return fake


def base(ws, path=""):
    return f"/api/sets/{ws['id']}{path}"


async def make_action(c, ws, cinema_id="670"):
    r = await c.post(base(ws, "/actions"), json={"type": "cinema_program", "cinema_id": cinema_id})
    assert r.status_code == 201, r.text
    return r.json()


async def test_action_lifecycle(app, db, fake):
    alice = await login(app, db, "alice")
    ws = await make_set(alice)
    assert (await alice.get(base(ws, "/actions"))).json() == []

    a = await make_action(alice, ws)
    assert a["enabled"] is True and a["compare_with"] == ["watchlist"] and a["min_rating"] is None
    assert "name" not in a and "cinemas" not in a
    assert a["cinema"]["name"] == "Babylon" and a["cinema"]["image_url"] == "https://img/670.png"
    assert fake.calls == [("get", ("670",))]

    b = await make_action(alice, ws, "59")  # one action per cinema; the same cinema may repeat
    await make_action(alice, ws, "59")
    assert [x["cinema"]["id"] for x in (await alice.get(base(ws, "/actions"))).json()] == [
        "670",
        "59",
        "59",
    ]

    r = await alice.patch(base(ws, f"/actions/{b['id']}"), json={"enabled": False})
    assert r.status_code == 200 and r.json()["enabled"] is False
    assert r.json()["cinema"]["id"] == "59"

    assert (await alice.delete(base(ws, f"/actions/{a['id']}"))).status_code == 204
    assert len((await alice.get(base(ws, "/actions"))).json()) == 2
    assert (await alice.delete(base(ws, f"/actions/{a['id']}"))).status_code == 404


async def _done():
    return None


async def test_identifying_setting_is_required_and_fixed(app, db, fake):
    # Only has to exist: the requests fail before using it.
    app.state.letterboxd = SimpleNamespace(aclose=lambda: _done())
    alice = await login(app, db, "alice")
    ws = await make_set(alice)
    post = lambda body: alice.post(base(ws, "/actions"), json=body)  # noqa: E731
    for bad, code in (
        ({"type": "nope"}, 422),
        ({"type": "cinema_program"}, 422),
        ({"type": "cinema_program", "cinema_id": "a b"}, 422),
        ({"type": "cinema_program", "cinema_id": "404"}, 404),  # not at Kinoheld
        ({"type": "cinema_program", "cinema_id": "670", "list_id": "abc12"}, 422),
        ({"type": "activity", "cinema_id": "670"}, 422),
        ({"type": "track_list"}, 422),
        ({"type": "track_dynamic_list", "list_id": "abc12"}, 422),
        ({"type": "cinema_program", "cinema_id": "670", "name": "x"}, 422),
    ):
        assert (await post(bad)).status_code == code, bad
    assert (await alice.get(base(ws, "/actions"))).json() == []

    a = await make_action(alice, ws)
    url = base(ws, f"/actions/{a['id']}")
    for body in ({"cinema_id": "60"}, {"cinema_ids": ["60"]}, {"name": "x"}, {"unknown": 1}):
        assert (await alice.patch(url, json=body)).status_code == 422, body
    assert (await alice.get(base(ws, "/actions"))).json()[0]["cinema"]["id"] == "670"


async def test_permissions_and_isolation(app, db, fake):
    alice = await login(app, db, "alice")
    bob = await login(app, db, "bob")
    carol = await login(app, db, "carol")
    ws = await make_set(alice)
    assert (await add_member(alice, ws, "bob", "viewer")).status_code == 201
    a = await make_action(alice, ws)

    # Viewers see actions but cannot change anything or use the selector.
    assert len((await bob.get(base(ws, "/actions"))).json()) == 1
    assert (
        await bob.post(base(ws, "/actions"), json={"type": "cinema_program", "cinema_id": "670"})
    ).status_code == 403
    assert (
        await bob.patch(base(ws, f"/actions/{a['id']}"), json={"enabled": False})
    ).status_code == 403
    assert (await bob.delete(base(ws, f"/actions/{a['id']}"))).status_code == 403
    assert (await bob.get(base(ws, "/cinemas/search?q=bab"))).status_code == 403
    assert (await bob.get(base(ws, "/cinemas/places?q=ber"))).status_code == 403
    # Non-members learn nothing.
    assert (await carol.get(base(ws, "/actions"))).status_code == 404
    # An action of another set is not reachable through this one.
    ws2 = await make_set(carol, "Other")
    assert (
        await carol.patch(base(ws2, f"/actions/{a['id']}"), json={"enabled": False})
    ).status_code == 404


async def test_cinema_search(app, db, fake):
    alice = await login(app, db, "alice")
    ws = await make_set(alice)

    r = await alice.get(base(ws, "/cinemas/search?q=babylon"))
    assert r.status_code == 200
    assert [c["name"] for c in r.json()] == ["Babylon", "Babylon Kino"]
    assert all(c["distance_km"] is None for c in r.json())
    assert r.json()[0]["image_url"] == "https://img/670.png"

    r = await alice.get(base(ws, "/cinemas/search?latitude=52.5&longitude=13.4&radius_km=20"))
    assert r.status_code == 200
    assert {c["id"]: c["distance_km"] for c in r.json()}["59"] == 2.3
    assert fake.calls[-1][2].latitude == 52.5 and fake.calls[-1][3] == 20

    # Searching does not cache anything.
    assert (await db.scalars(select(KinoheldCinema))).first() is None

    for bad in (
        "",  # nothing to search for
        "?q=a",  # too short
        "?latitude=52.5",  # half a location
        "?latitude=99&longitude=1",
        "?latitude=52.5&longitude=13.4&radius_km=14",
        "?latitude=52.5&longitude=13.4&radius_km=101",
    ):
        r = await alice.get(base(ws, "/cinemas/search" + bad))
        assert r.status_code == 422, bad

    r = await alice.get(base(ws, "/cinemas/places?q=10115"))
    assert r.json() == [{"id": "1149", "name": "Berlin", "latitude": 52.5, "longitude": 13.4}]
    assert (await alice.get(base(ws, "/cinemas/places?q=a"))).status_code == 422


async def test_upstream_errors(app, db, fake):
    alice = await login(app, db, "alice")
    ws = await make_set(alice)
    for error, status in (
        (RateLimited(), 429),
        (Unavailable("down"), 502),
        (InvalidRequest("no"), 422),
    ):
        fake.error = error
        assert (await alice.get(base(ws, "/cinemas/search?q=abc"))).status_code == status
        assert (await alice.get(base(ws, "/cinemas/places?q=abc"))).status_code == status
        r = await alice.post(
            base(ws, "/actions"), json={"type": "cinema_program", "cinema_id": "670"}
        )
        assert r.status_code == status
    assert (await alice.get(base(ws, "/actions"))).json() == []


async def test_stale_cinema_is_refreshed_and_falls_back_when_kinoheld_is_down(app, db, fake):
    alice = await login(app, db, "alice")
    ws = await make_set(alice)
    await make_action(alice, ws)

    old = await db.get(KinoheldCinema, "670")
    old.fetched_at = datetime.now(UTC) - timedelta(days=31)
    old.name = "Old name"
    await db.commit()

    # Another action for the same (stale) cinema refreshes it.
    fake.calls.clear()
    b = await make_action(alice, ws)
    assert fake.calls == [("get", ("670",))]
    assert b["cinema"]["name"] == "Babylon"

    # Stale copy + Kinoheld down: the stale copy is good enough.
    db.expire_all()
    (await db.get(KinoheldCinema, "670")).fetched_at = datetime.now(UTC) - timedelta(days=31)
    await db.commit()
    fake.error = Unavailable("down")
    r = await alice.post(base(ws, "/actions"), json={"type": "cinema_program", "cinema_id": "670"})
    assert r.status_code == 201


async def test_deleting_the_set_removes_actions(app, db, fake):
    alice = await login(app, db, "alice")
    ws = await make_set(alice)
    await make_action(alice, ws)
    assert (await alice.delete(base(ws))).status_code == 204
    from letterboxd_mate.models import Action

    assert (await db.scalars(select(Action))).first() is None
    assert (await db.get(KinoheldCinema, "670")) is not None  # the cache outlives sets


async def test_admin_cache_browser_lists_cinemas(app, db, fake):
    alice = await login(app, db, "alice")
    bob = await login(app, db, "bob")
    ws1, ws2 = await make_set(alice, "One"), await make_set(bob, "Two")
    await make_action(alice, ws1)
    await make_action(alice, ws1)  # twice in one set still counts once
    await make_action(alice, ws1, "60")
    await make_action(bob, ws2)

    admin = await admin_login(app, db)
    kinds = {k["kind"]: k for k in (await admin.get("/api/admin/cache")).json()}
    assert kinds["kinoheld-cinemas"]["count"] == 2
    assert kinds["kinoheld-cinemas"]["ttl_seconds"] == 30 * 86400

    r = await admin.get("/api/admin/cache/kinoheld-cinemas")
    items = {i["id"]: i for i in r.json()["items"]}
    assert r.json()["total"] == 2
    assert items["670"]["set_count"] == 2 and items["60"]["set_count"] == 1
    assert items["670"]["stale"] is False
    assert items["670"]["image_url"] == "https://img/670.png"
    assert (await admin.get("/api/admin/cache/kinoheld-cinemas?q=kino")).json()["total"] == 1
    assert (await alice.get("/api/admin/cache/kinoheld-cinemas")).status_code == 403


async def test_adding_a_cinema_refreshes_a_cached_copy_that_is_still_fresh(app, db, fake):
    alice = await login(app, db, "alice")
    ws = await make_set(alice)
    await make_action(alice, ws)
    cached = await db.get(KinoheldCinema, "670")
    cached.image_url = None  # e.g. cached before pictures existed; fetched_at is still recent
    await db.commit()

    b = await make_action(alice, ws)
    assert b["cinema"]["image_url"] == "https://img/670.png"

    # Kinoheld down: the cached copy is still used.
    fake.error = Unavailable("down")
    r = await alice.post(base(ws, "/actions"), json={"type": "cinema_program", "cinema_id": "670"})
    assert r.status_code == 201


def test_place_relevance_ranking():
    from letterboxd_mate.services.actions import place_relevance

    names = [
        "Kettig bei Koblenz am Rhein",
        "Koblenz am Rhein",
        "Koblenz",
        "Vorkoblenz",
        "Nowhere",
    ]
    ranked = sorted(names, key=lambda n: place_relevance("koblenz", n))
    assert ranked == [
        "Koblenz",  # exact
        "Koblenz am Rhein",  # starts with it
        "Kettig bei Koblenz am Rhein",  # a word starts with it
        "Vorkoblenz",  # merely contains it
        "Nowhere",  # e.g. matched by postcode
    ]
    # accents and case do not matter
    assert place_relevance("MÜNCHEN", "Munchen") == (0, -1.0)
    assert place_relevance("muenchen", "München")[0] == 4


async def test_compare_with(app, db, fake):
    alice = await login(app, db, "alice")
    ws = await make_set(alice)
    a = await make_action(alice, ws)
    url = base(ws, f"/actions/{a['id']}")
    r = await alice.patch(url, json={"compare_with": ["watchlist", "watchlist"]})
    assert r.status_code == 200 and r.json()["compare_with"] == ["watchlist"]
    for bad in (["diary"], "watchlist"):
        assert (await alice.patch(url, json={"compare_with": bad})).status_code == 422, bad
    r = await alice.patch(url, json={"compare_with": []})  # none is allowed
    assert r.status_code == 200 and r.json()["compare_with"] == []
    assert (await alice.get(base(ws, "/actions"))).json()[0]["compare_with"] == []


async def test_minimum_rating_is_optional_and_validated(app, db, fake):
    alice = await login(app, db, "alice")
    ws = await make_set(alice)
    a = await make_action(alice, ws)
    assert a["min_rating"] is None
    url = base(ws, f"/actions/{a['id']}")

    r = await alice.patch(url, json={"min_rating": 4.5})
    assert r.status_code == 200 and r.json()["min_rating"] == 4.5
    r = await alice.patch(url, json={"enabled": False})  # left out: unchanged
    assert r.json()["min_rating"] == 4.5
    for bad in (0, 5.5, 3.3):
        assert (await alice.patch(url, json={"min_rating": bad})).status_code in (400, 422)
    r = await alice.patch(url, json={"min_rating": None})  # explicit null: no minimum
    assert r.json()["min_rating"] is None

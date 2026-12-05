from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select
from test_admin_api import admin_login
from test_workspaces_api import add_member, login, make_workspace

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
    return f"/api/workspaces/{ws['id']}{path}"


async def make_action(c, ws, name="Berlin cinemas"):
    r = await c.post(base(ws, "/actions"), json={"type": "cinema_program", "name": name})
    assert r.status_code == 201, r.text
    return r.json()


async def test_action_lifecycle_and_cinema_list(app, db, fake):
    alice = await login(app, db, "alice")
    ws = await make_workspace(alice)
    assert (await alice.get(base(ws, "/actions"))).json() == []

    a = await make_action(alice, ws, "  Berlin cinemas ")
    assert a["name"] == "Berlin cinemas" and a["enabled"] is True and a["cinemas"] == []
    assert a["compare_with"] == ["watchlist"]

    r = await alice.patch(
        base(ws, f"/actions/{a['id']}"), json={"cinema_ids": ["670", "60", "670"]}
    )
    assert r.status_code == 200, r.text
    assert [c["name"] for c in r.json()["cinemas"]] == ["Babylon", "Babylon Kino"]  # sorted by name
    assert fake.calls == [("get", ("670", "60"))]
    assert r.json()["cinemas"][0]["image_url"] == "https://img/670.png"

    # Replacing the list keeps what is cached and only fetches what is new.
    fake.calls.clear()
    r = await alice.patch(base(ws, f"/actions/{a['id']}"), json={"cinema_ids": ["60", "59"]})
    assert [c["id"] for c in r.json()["cinemas"]] == ["60", "59"]
    assert fake.calls == [("get", ("59",))]

    r = await alice.patch(base(ws, f"/actions/{a['id']}"), json={"enabled": False, "name": "Off"})
    assert (r.json()["enabled"], r.json()["name"], len(r.json()["cinemas"])) == (False, "Off", 2)

    r = await alice.patch(base(ws, f"/actions/{a['id']}"), json={"cinema_ids": []})
    assert r.json()["cinemas"] == []
    assert [x["id"] for x in (await alice.get(base(ws, "/actions"))).json()] == [a["id"]]

    assert (await alice.delete(base(ws, f"/actions/{a['id']}"))).status_code == 204
    assert (await alice.get(base(ws, "/actions"))).json() == []
    assert (await alice.delete(base(ws, f"/actions/{a['id']}"))).status_code == 404


async def test_action_validation(app, db, fake):
    alice = await login(app, db, "alice")
    ws = await make_workspace(alice)
    for bad in (
        {"type": "nope", "name": "x"},
        {"type": "cinema_program", "name": ""},
        {"type": "cinema_program"},
    ):
        assert (await alice.post(base(ws, "/actions"), json=bad)).status_code == 422
    a = await make_action(alice, ws)
    url = base(ws, f"/actions/{a['id']}")
    assert (await alice.patch(url, json={"name": "x" * 81})).status_code == 422
    assert (await alice.patch(url, json={"cinema_ids": ["a b"]})).status_code == 422
    assert (await alice.patch(url, json={"unknown": 1})).status_code == 422
    assert (
        await alice.patch(url, json={"cinema_ids": ["404"]})
    ).status_code == 404  # not at Kinoheld
    assert (await alice.get(base(ws, "/actions"))).json()[0]["cinemas"] == []


async def test_permissions_and_isolation(app, db, fake):
    alice = await login(app, db, "alice")
    bob = await login(app, db, "bob")
    carol = await login(app, db, "carol")
    ws = await make_workspace(alice)
    assert (await add_member(alice, ws, "bob", "viewer")).status_code == 201
    a = await make_action(alice, ws)

    # Viewers see actions but cannot change anything or use the selector.
    assert len((await bob.get(base(ws, "/actions"))).json()) == 1
    assert (
        await bob.post(base(ws, "/actions"), json={"type": "cinema_program", "name": "x"})
    ).status_code == 403
    assert (
        await bob.patch(base(ws, f"/actions/{a['id']}"), json={"enabled": False})
    ).status_code == 403
    assert (await bob.delete(base(ws, f"/actions/{a['id']}"))).status_code == 403
    assert (await bob.get(base(ws, "/cinemas/search?q=bab"))).status_code == 403
    assert (await bob.get(base(ws, "/cinemas/places?q=ber"))).status_code == 403
    # Non-members learn nothing.
    assert (await carol.get(base(ws, "/actions"))).status_code == 404
    # An action of another workspace is not reachable through this one.
    ws2 = await make_workspace(carol, "Other")
    assert (
        await carol.patch(base(ws2, f"/actions/{a['id']}"), json={"enabled": False})
    ).status_code == 404


async def test_cinema_search(app, db, fake):
    alice = await login(app, db, "alice")
    ws = await make_workspace(alice)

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
    ws = await make_workspace(alice)
    a = await make_action(alice, ws)
    for error, status in (
        (RateLimited(), 429),
        (Unavailable("down"), 502),
        (InvalidRequest("no"), 422),
    ):
        fake.error = error
        assert (await alice.get(base(ws, "/cinemas/search?q=abc"))).status_code == status
        assert (await alice.get(base(ws, "/cinemas/places?q=abc"))).status_code == status
        r = await alice.patch(base(ws, f"/actions/{a['id']}"), json={"cinema_ids": ["670"]})
        assert r.status_code == status


async def test_stale_cinema_is_refreshed_and_falls_back_when_kinoheld_is_down(app, db, fake):
    alice = await login(app, db, "alice")
    ws = await make_workspace(alice)
    a = await make_action(alice, ws)
    url = base(ws, f"/actions/{a['id']}")
    await alice.patch(url, json={"cinema_ids": ["670"]})

    old = await db.get(KinoheldCinema, "670")
    old.fetched_at = datetime.now(UTC) - timedelta(days=31)
    old.name = "Old name"
    await db.commit()

    # A second action using the same (stale) cinema refreshes it.
    b = await make_action(alice, ws, "Second")
    fake.calls.clear()
    r = await alice.patch(base(ws, f"/actions/{b['id']}"), json={"cinema_ids": ["670"]})
    assert fake.calls == [("get", ("670",))]
    assert r.json()["cinemas"][0]["name"] == "Babylon"

    # Stale copy + Kinoheld down: the stale copy is good enough.
    db.expire_all()
    (await db.get(KinoheldCinema, "670")).fetched_at = datetime.now(UTC) - timedelta(days=31)
    await db.commit()
    c = await make_action(alice, ws, "Third")
    fake.error = Unavailable("down")
    r = await alice.patch(base(ws, f"/actions/{c['id']}"), json={"cinema_ids": ["670"]})
    assert r.status_code == 200


async def test_deleting_the_workspace_removes_actions(app, db, fake):
    alice = await login(app, db, "alice")
    ws = await make_workspace(alice)
    a = await make_action(alice, ws)
    await alice.patch(base(ws, f"/actions/{a['id']}"), json={"cinema_ids": ["670"]})
    assert (await alice.delete(base(ws))).status_code == 204
    from letterboxd_mate.models import Action, ActionCinema

    assert (await db.scalars(select(Action))).first() is None
    assert (await db.scalars(select(ActionCinema))).first() is None
    assert (await db.get(KinoheldCinema, "670")) is not None  # the cache outlives workspaces


async def test_admin_cache_browser_lists_cinemas(app, db, fake):
    alice = await login(app, db, "alice")
    bob = await login(app, db, "bob")
    ws1, ws2 = await make_workspace(alice, "One"), await make_workspace(bob, "Two")
    for c, ws in ((alice, ws1), (bob, ws2)):
        a1, a2 = await make_action(c, ws, "A"), await make_action(c, ws, "B")
        for a in (a1, a2):
            await c.patch(base(ws, f"/actions/{a['id']}"), json={"cinema_ids": ["670"]})
    await alice.patch(
        base(ws1, f"/actions/{(await alice.get(base(ws1, '/actions'))).json()[0]['id']}"),
        json={"cinema_ids": ["670", "60"]},
    )

    admin = await admin_login(app, db)
    kinds = {k["kind"]: k for k in (await admin.get("/api/admin/cache")).json()}
    assert kinds["kinoheld-cinemas"]["count"] == 2
    assert kinds["kinoheld-cinemas"]["ttl_seconds"] == 30 * 86400

    r = await admin.get("/api/admin/cache/kinoheld-cinemas")
    items = {i["id"]: i for i in r.json()["items"]}
    assert r.json()["total"] == 2
    assert items["670"]["workspace_count"] == 2 and items["60"]["workspace_count"] == 1
    assert items["670"]["stale"] is False
    assert items["670"]["image_url"] == "https://img/670.png"
    assert (await admin.get("/api/admin/cache/kinoheld-cinemas?q=kino")).json()["total"] == 1
    assert (await alice.get("/api/admin/cache/kinoheld-cinemas")).status_code == 403


async def test_adding_a_cinema_refreshes_a_cached_copy_that_is_still_fresh(app, db, fake):
    alice = await login(app, db, "alice")
    ws = await make_workspace(alice)
    a, b = await make_action(alice, ws, "A"), await make_action(alice, ws, "B")
    await alice.patch(base(ws, f"/actions/{a['id']}"), json={"cinema_ids": ["670"]})
    cached = await db.get(KinoheldCinema, "670")
    cached.image_url = None  # e.g. cached before pictures existed; fetched_at is still recent
    await db.commit()

    r = await alice.patch(base(ws, f"/actions/{b['id']}"), json={"cinema_ids": ["670"]})
    assert r.json()["cinemas"][0]["image_url"] == "https://img/670.png"

    # Kinoheld down: the cached copy is still used.
    fake.error = Unavailable("down")
    c = await make_action(alice, ws, "C")
    r = await alice.patch(base(ws, f"/actions/{c['id']}"), json={"cinema_ids": ["670"]})
    assert r.status_code == 200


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
    ws = await make_workspace(alice)
    a = await make_action(alice, ws)
    url = base(ws, f"/actions/{a['id']}")
    r = await alice.patch(url, json={"compare_with": ["watchlist", "watchlist"]})
    assert r.status_code == 200 and r.json()["compare_with"] == ["watchlist"]
    for bad in ([], ["diary"], "watchlist"):
        assert (await alice.patch(url, json={"compare_with": bad})).status_code == 422, bad
    assert (await alice.get(base(ws, "/actions"))).json()[0]["compare_with"] == ["watchlist"]

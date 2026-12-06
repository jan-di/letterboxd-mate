"""Action types activity, track_list and track_dynamic_list (docs/spec/actions.md)."""

import uuid

import pytest
from sqlalchemy import select
from test_actions_api import FakeKinoheld, cinema
from test_admin_api import admin_login
from test_sets_api import add_member, login, make_set

from letterboxd_mate.letterboxd import ListSummary, NotFound, Unavailable
from letterboxd_mate.models import Task
from letterboxd_mate.services import tasks as tasks_svc
from letterboxd_mate.services.letterboxd_lists import InvalidInput, parse_list_url


def a_list(lid="abc12", name="Top 10", films=10, owner="alice") -> ListSummary:
    return ListSummary.model_validate(
        {
            "id": lid,
            "name": name,
            "filmCount": films,
            "owner": {"id": "o1", "username": owner, "displayName": owner.title()},
            "links": [
                {
                    "type": "letterboxd",
                    "url": f"https://letterboxd.com/{owner}/list/{name.lower().replace(' ', '-')}/",
                }
            ],
        }
    )


class FakeLetterboxd:
    def __init__(self, *lists: ListSummary):
        self.lists = {x.id: x for x in lists}
        self.calls: list[tuple] = []
        self.error: Exception | None = None

    async def aclose(self):
        pass

    async def get_list(self, list_id):
        self.calls.append(("get_list", list_id))
        if self.error:
            raise self.error
        if list_id not in self.lists:
            raise NotFound("nope")
        return self.lists[list_id]

    async def search_lists(self, query, limit=10):
        self.calls.append(("search_lists", query))
        if self.error:
            raise self.error
        return [x for x in self.lists.values() if query.lower() in x.name.lower()]


@pytest.fixture
def fake(app):
    fake = FakeLetterboxd(a_list(), a_list("def34", "Top 100 Horror", 100, "bob"))
    app.state.letterboxd = fake
    app.state.kinoheld = FakeKinoheld(cinema())
    return fake


def base(ws, path=""):
    return f"/api/sets/{ws['id']}{path}"


async def make(c, ws, type_, **ids):
    """Create an action; the identifying setting defaults to what the type needs."""
    if type_ == "cinema_program":
        ids.setdefault("cinema_id", "670")
    if type_ == "track_list":
        ids.setdefault("list_id", "abc12")
    r = await c.post(base(ws, "/actions"), json={"type": type_, **ids})
    assert r.status_code == 201, r.text
    return r.json()


def test_parse_list_url():
    assert parse_list_url("https://boxd.it/abc12") == ("lid", "abc12")
    assert parse_list_url("boxd.it/abc12/") == ("lid", "abc12")
    assert parse_list_url("https://letterboxd.com/Official/list/Top-250/") == (
        "site",
        "official",
        "top-250",
    )
    assert parse_list_url("letterboxd.com/official/list/top-250/detail/") == (
        "site",
        "official",
        "top-250",
    )
    for bad in (
        "https://letterboxd.com/alice/",
        "https://letterboxd.com/alice/films/",
        "https://evil.example/alice/list/top-10/",
        "https://boxd.it/",
        "https://boxd.it/a/b",
        "https://boxd.it.evil.example/abc12",
        "ftp://boxd.it/abc12",
        "https://boxd.it/a b",
    ):
        with pytest.raises(InvalidInput):
            parse_list_url(bad)


async def test_new_actions_start_with_all_options(app, db, fake):
    alice = await login(app, db, "alice")
    ws = await make_set(alice)

    a = await make(alice, ws, "activity")
    assert a["activity_types"] == ["diary", "review", "watchlist", "like", "rating"]
    assert (a["compare_with"], a["list"], a["sort"], a["limit"]) == (None, None, None, None)
    assert (a["track_next_unwatched"], a["show_rank"]) == (None, None)

    t = await make(alice, ws, "track_list")
    assert (t["list"]["id"], t["track_next_unwatched"], t["show_rank"]) == ("abc12", True, True)
    assert (t["activity_types"], t["compare_with"], t["sort"]) == (None, None, None)

    d = await make(alice, ws, "track_dynamic_list")
    assert (d["sort"], d["limit"], d["track_next_unwatched"], d["show_rank"]) == (
        "popularity",
        100,
        True,
        True,
    )
    assert d["list"] is None

    c = await make(alice, ws, "cinema_program")
    assert c["compare_with"] == ["watchlist"] and c["activity_types"] is None


async def test_activity_types(app, db, fake):
    alice = await login(app, db, "alice")
    ws = await make_set(alice)
    a = await make(alice, ws, "activity")
    url = base(ws, f"/actions/{a['id']}")
    r = await alice.patch(url, json={"activity_types": ["rating", "diary", "rating"]})
    assert r.status_code == 200 and r.json()["activity_types"] == ["diary", "rating"]  # canonical
    for bad in (["follow"], "diary"):
        assert (await alice.patch(url, json={"activity_types": bad})).status_code == 422, bad
    r = await alice.patch(url, json={"activity_types": []})  # none is allowed
    assert r.status_code == 200 and r.json()["activity_types"] == []
    assert (await alice.get(base(ws, "/actions"))).json()[0]["activity_types"] == []


async def test_dynamic_list_settings(app, db, fake):
    alice = await login(app, db, "alice")
    ws = await make_set(alice)
    d = await make(alice, ws, "track_dynamic_list")
    url = base(ws, f"/actions/{d['id']}")
    r = await alice.patch(
        url,
        json={
            "sort": "popularity_year",
            "limit": 250,
            "track_next_unwatched": False,
            "show_rank": False,
        },
    )
    assert r.status_code == 200, r.text
    got = r.json()
    assert (got["sort"], got["limit"], got["track_next_unwatched"], got["show_rank"]) == (
        "popularity_year",
        250,
        False,
        False,
    )
    for bad in ({"sort": "best_match"}, {"sort": "FilmPopularity"}, {"limit": 0}, {"limit": 1001}):
        assert (await alice.patch(url, json=bad)).status_code == 422, bad
    assert (await alice.patch(url, json={"limit": 1000})).json()["limit"] == 1000
    # nothing of the above leaked into the stored values
    assert (await alice.get(base(ws, "/actions"))).json()[0]["sort"] == "popularity_year"


async def test_settings_of_other_types_are_rejected(app, db, fake):
    alice = await login(app, db, "alice")
    ws = await make_set(alice)
    activity = await make(alice, ws, "activity")
    track = await make(alice, ws, "track_list")
    dynamic = await make(alice, ws, "track_dynamic_list")
    cinema = await make(alice, ws, "cinema_program")
    fake.calls.clear()
    cases = [
        (activity, {"show_rank": True}),
        (activity, {"compare_with": ["watchlist"]}),
        (track, {"sort": "popularity"}),
        (track, {"limit": 5}),
        (track, {"activity_types": ["diary"]}),
        (dynamic, {"list_id": "abc12"}),
        (track, {"list_id": "def34"}),  # the list is chosen at creation only
        (cinema, {"track_next_unwatched": True}),
        (cinema, {"list_id": "abc12"}),
    ]
    for action, body in cases:
        r = await alice.patch(base(ws, f"/actions/{action['id']}"), json=body)
        assert r.status_code == 422, (action["type"], body)
    assert fake.calls == []


async def test_list_selector_search_and_resolve(app, db, fake):
    alice = await login(app, db, "alice")
    ws = await make_set(alice)

    r = await alice.get(base(ws, "/letterboxd-lists/search?q=top"))
    assert r.status_code == 200
    assert [(x["id"], x["owner_username"], x["film_count"]) for x in r.json()] == [
        ("abc12", "alice", 10),
        ("def34", "bob", 100),
    ]
    assert (await alice.get(base(ws, "/letterboxd-lists/search?q=t"))).status_code == 422

    r = await alice.post(
        base(ws, "/letterboxd-lists/resolve"), json={"url": "https://boxd.it/def34"}
    )
    assert r.status_code == 200 and r.json()["name"] == "Top 100 Horror"
    r = await alice.post(
        base(ws, "/letterboxd-lists/resolve"),
        json={"url": "https://letterboxd.com/Bob/list/top-100-horror/"},
    )
    assert r.status_code == 200 and r.json()["id"] == "def34"
    for bad, code in (
        ("https://boxd.it/nope", 404),
        ("https://letterboxd.com/alice/list/top-100-horror/", 404),  # wrong owner
        ("https://letterboxd.com/bob/list/unknown/", 404),
        ("https://letterboxd.com/bob/", 422),
    ):
        r = await alice.post(base(ws, "/letterboxd-lists/resolve"), json={"url": bad})
        assert r.status_code == code, bad


async def test_track_list_is_created_with_its_list(app, db, fake):
    alice = await login(app, db, "alice")
    ws = await make_set(alice)
    t = await make(alice, ws, "track_list", list_id="def34")
    assert t["list"] == {
        "id": "def34",
        "name": "Top 100 Horror",
        "owner_username": "bob",
        "owner_display_name": "Bob",
        "film_count": 100,
    }
    r = await alice.patch(base(ws, f"/actions/{t['id']}"), json={"show_rank": False})
    assert r.json()["show_rank"] is False and r.json()["list"]["id"] == "def34"

    for bad, code in (("nope", 404), ("../x", 404)):
        r = await alice.post(base(ws, "/actions"), json={"type": "track_list", "list_id": bad})
        assert r.status_code == code, bad
    assert len((await alice.get(base(ws, "/actions"))).json()) == 1


async def test_list_selector_permissions_and_upstream(app, db, fake):
    alice = await login(app, db, "alice")
    bob = await login(app, db, "bob")
    ws = await make_set(alice)
    await add_member(alice, ws, "bob", "viewer")
    body = {"type": "track_list", "list_id": "abc12"}

    assert (await bob.get(base(ws, "/letterboxd-lists/search?q=top"))).status_code == 403
    assert (
        await bob.post(base(ws, "/letterboxd-lists/resolve"), json={"url": "boxd.it/abc12"})
    ).status_code == 403
    assert (await bob.post(base(ws, "/actions"), json=body)).status_code == 403

    fake.error = Unavailable("down")
    assert (await alice.get(base(ws, "/letterboxd-lists/search?q=top"))).status_code == 502
    assert (await alice.post(base(ws, "/actions"), json=body)).status_code == 502

    # Not configured: lists are unavailable, other actions still work.
    app.state.letterboxd = None
    assert (await alice.post(base(ws, "/actions"), json=body)).status_code == 503
    assert (await alice.get(base(ws, "/letterboxd-lists/search?q=top"))).status_code == 503
    assert (await alice.post(base(ws, "/actions"), json={"type": "activity"})).status_code == 201
    assert (await alice.get(base(ws, "/actions"))).json()[0]["type"] == "activity"


async def test_list_snapshot_is_cached_and_browsable_by_admin(app, db, fake):
    alice = await login(app, db, "alice")
    ws = await make_set(alice)
    for _ in range(2):
        await make(alice, ws, "track_list")

    admin = await admin_login(app, db)
    kinds = {k["kind"]: k for k in (await admin.get("/api/admin/cache")).json()}
    assert kinds["letterboxd-lists"]["count"] == 1
    assert kinds["letterboxd-lists"]["ttl_seconds"] == 86400
    r = await admin.get("/api/admin/cache/letterboxd-lists")
    (item,) = r.json()["items"]
    assert (item["id"], item["name"], item["set_count"], item["stale"]) == (
        "abc12",
        "Top 10",
        1,
        False,
    )
    assert (await admin.get("/api/admin/cache/letterboxd-lists?q=ALICE")).json()["total"] == 1
    assert (await admin.get("/api/admin/cache/letterboxd-lists?q=zzz")).json()["total"] == 0
    assert (await alice.get("/api/admin/cache/letterboxd-lists")).status_code == 403


async def test_test_run_is_queued_once_with_force(app, db, fake):
    alice = await login(app, db, "alice")
    ws = await make_set(alice)
    a = await make(alice, ws, "activity")
    url = base(ws, f"/actions/{a['id']}/test")

    assert (await alice.post(url)).status_code == 202
    tasks = list(await db.scalars(select(Task).where(Task.type == "action.activity.run")))
    assert [(t.payload, t.max_attempts) for t in tasks] == [
        ({"action_id": a["id"], "force": True}, 1)
    ]
    r = await alice.post(url)  # queued already
    assert r.status_code == 409 and "already" in r.json()["detail"]

    # Also while a scheduled run of the action is open, and again once everything is done.
    tasks[0].status = "done"
    await db.commit()
    await tasks_svc.enqueue(
        db,
        "action.activity.run",
        {"action_id": a["id"]},
        dedupe_key=f"action.activity.run:{a['id']}",
    )
    await db.commit()
    assert (await alice.post(url)).status_code == 409


async def test_test_run_needs_something_to_do_and_a_manager(app, db, fake):
    alice = await login(app, db, "alice")
    bob = await login(app, db, "bob")
    ws = await make_set(alice)
    await add_member(alice, ws, "bob")
    a = await make(alice, ws, "activity")
    url = base(ws, f"/actions/{a['id']}/test")

    assert (await bob.post(url)).status_code == 403
    for changes in ({"enabled": False}, {"enabled": True, "activity_types": []}):
        await alice.patch(base(ws, f"/actions/{a['id']}"), json=changes)
        assert (await alice.post(url)).status_code == 422, changes
    t = await make(alice, ws, "track_list")
    await alice.patch(base(ws, f"/actions/{t['id']}"), json={"track_next_unwatched": False})
    assert (await alice.post(base(ws, f"/actions/{t['id']}/test"))).status_code == 422
    assert (await alice.post(base(ws, f"/actions/{uuid.uuid4()}/test"))).status_code == 404
    assert list(await db.scalars(select(Task))) == []

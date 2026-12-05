"""The Letterboxd users control, common to every action type (docs/spec/actions.md)."""

import pytest
from test_letterboxd_users_api import FakeLetterboxd, member
from test_workspaces_api import add_member, login, make_workspace


@pytest.fixture
def fake(app):
    fake = FakeLetterboxd(
        member("A1", "alice", "Alice A"),
        member("B2", "bob", "Bob B"),
        member("C3", "carol", "Carol"),
    )
    app.state.letterboxd = fake
    return fake


def base(ws, path=""):
    return f"/api/workspaces/{ws['id']}{path}"


async def setup(app, db):
    alice = await login(app, db, "owner")
    ws = await make_workspace(alice)
    for lid in ("A1", "B2"):
        r = await alice.post(base(ws, "/letterboxd-users"), json={"letterboxd_id": lid})
        assert r.status_code == 201, r.text
    return alice, ws


async def test_default_is_all_users_for_every_type(app, db, fake):
    alice, ws = await setup(app, db)
    for body in ({"type": "activity"}, {"type": "track_dynamic_list"}):
        r = await alice.post(base(ws, "/actions"), json=body)
        assert r.status_code == 201 and r.json()["letterboxd_users"] is None


async def test_restrict_and_release(app, db, fake):
    alice, ws = await setup(app, db)
    a = (await alice.post(base(ws, "/actions"), json={"type": "activity"})).json()
    url = base(ws, f"/actions/{a['id']}")

    r = await alice.patch(url, json={"letterboxd_user_ids": ["B2", "A1", "B2"]})
    assert r.status_code == 200, r.text
    assert [u["username"] for u in r.json()["letterboxd_users"]] == ["alice", "bob"]
    listed = (await alice.get(base(ws, "/actions"))).json()[0]
    assert [u["id"] for u in listed["letterboxd_users"]] == ["A1", "B2"]

    # Other settings leave the restriction alone; explicit null means all again.
    r = await alice.patch(url, json={"enabled": False})
    assert len(r.json()["letterboxd_users"]) == 2
    r = await alice.patch(url, json={"letterboxd_user_ids": ["A1"]})
    assert [u["id"] for u in r.json()["letterboxd_users"]] == ["A1"]
    r = await alice.patch(url, json={"letterboxd_user_ids": None})
    assert r.status_code == 200 and r.json()["letterboxd_users"] is None


async def test_selection_is_validated(app, db, fake):
    alice, ws = await setup(app, db)
    a = (await alice.post(base(ws, "/actions"), json={"type": "activity"})).json()
    url = base(ws, f"/actions/{a['id']}")
    for bad in ([], ["C3"], ["A1", "C3"], ["nope"], "A1"):  # C3 exists but is not in the workspace
        r = await alice.patch(url, json={"letterboxd_user_ids": bad})
        assert r.status_code == 422, bad
    assert (await alice.get(base(ws, "/actions"))).json()[0]["letterboxd_users"] is None


async def test_viewers_cannot_change_it(app, db, fake):
    alice, ws = await setup(app, db)
    bob = await login(app, db, "bob")
    await add_member(alice, ws, "bob", "viewer")
    a = (await alice.post(base(ws, "/actions"), json={"type": "activity"})).json()
    r = await bob.patch(base(ws, f"/actions/{a['id']}"), json={"letterboxd_user_ids": ["A1"]})
    assert r.status_code == 403


async def test_removing_a_user_updates_selections(app, db, fake):
    alice, ws = await setup(app, db)
    one = (await alice.post(base(ws, "/actions"), json={"type": "activity"})).json()
    two = (await alice.post(base(ws, "/actions"), json={"type": "activity"})).json()
    await alice.patch(base(ws, f"/actions/{one['id']}"), json={"letterboxd_user_ids": ["A1", "B2"]})
    await alice.patch(base(ws, f"/actions/{two['id']}"), json={"letterboxd_user_ids": ["A1"]})

    assert (await alice.delete(base(ws, "/letterboxd-users/A1"))).status_code == 204
    by_id = {a["id"]: a for a in (await alice.get(base(ws, "/actions"))).json()}
    assert [u["id"] for u in by_id[one["id"]]["letterboxd_users"]] == ["B2"]
    assert by_id[two["id"]]["letterboxd_users"] == []  # emptied: stays restricted, to nobody

    # A manager can pick users again, or go back to all.
    r = await alice.patch(base(ws, f"/actions/{two['id']}"), json={"letterboxd_user_ids": ["B2"]})
    assert [u["id"] for u in r.json()["letterboxd_users"]] == ["B2"]
    r = await alice.patch(base(ws, f"/actions/{one['id']}"), json={"letterboxd_user_ids": None})
    assert r.json()["letterboxd_users"] is None

    # Another workspace's selection of the same user is untouched.
    other = await make_workspace(alice, "Other")
    await alice.post(base(other, "/letterboxd-users"), json={"letterboxd_id": "B2"})
    o = (await alice.post(base(other, "/actions"), json={"type": "activity"})).json()
    await alice.patch(base(other, f"/actions/{o['id']}"), json={"letterboxd_user_ids": ["B2"]})
    await alice.delete(base(ws, "/letterboxd-users/B2"))
    assert (await alice.get(base(other, "/actions"))).json()[0]["letterboxd_users"][0]["id"] == "B2"

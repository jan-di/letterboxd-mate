import uuid

from httpx import ASGITransport, AsyncClient

from letterboxd_mate.services import auth

PW = "correct horse battery"


async def login(app, db, name) -> AsyncClient:
    """A separate client (own cookie jar) logged in as `name`, created if needed."""
    if await auth.get_user_by_name(db, name) is None:
        await auth.create_user(db, name, PW)
        await db.commit()
    c = AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test", headers={"X-Mate-CSRF": "1"}
    )
    r = await c.post("/api/auth/login", json={"username": name, "password": PW})
    assert r.status_code == 200
    return c


async def make_workspace(c, name="Movie night") -> dict:
    r = await c.post("/api/workspaces", json={"name": name})
    assert r.status_code == 201, r.text
    return r.json()


async def add_member(c, ws, username, role="viewer"):
    return await c.post(
        f"/api/workspaces/{ws['id']}/members", json={"username": username, "role": role}
    )


async def user_id(c) -> str:
    return (await c.get("/api/auth/me")).json()["id"]


async def test_requires_login(client):
    assert (await client.get("/api/workspaces")).status_code == 401
    assert (await client.post("/api/workspaces", json={"name": "x"})).status_code == 401


async def test_create_makes_creator_manager_and_lists(app, db):
    alice = await login(app, db, "alice")
    ws = await make_workspace(alice, "  Movie night  ")
    assert ws["name"] == "Movie night" and ws["role"] == "manager"

    assert (await alice.get("/api/workspaces")).json() == [ws]
    assert (await alice.get(f"/api/workspaces/{ws['id']}")).json() == ws
    members = (await alice.get(f"/api/workspaces/{ws['id']}/members")).json()
    assert [(m["username"], m["role"]) for m in members] == [("alice", "manager")]


async def test_create_validates_name(app, db):
    alice = await login(app, db, "alice")
    for bad in ("", "   ", "x" * 81):
        r = await alice.post("/api/workspaces", json={"name": bad})
        assert r.status_code == 422, bad


async def test_non_members_cannot_see_or_touch(app, db):
    alice, bob = await login(app, db, "alice"), await login(app, db, "bob")
    ws = await make_workspace(alice)
    base = f"/api/workspaces/{ws['id']}"

    assert (await bob.get("/api/workspaces")).json() == []
    assert (await bob.get(base)).status_code == 404
    assert (await bob.get(f"{base}/members")).status_code == 404
    assert (await add_member(bob, ws, "bob", "manager")).status_code == 404
    assert (await bob.delete(base)).status_code == 404
    assert (await bob.get(f"/api/workspaces/{uuid.uuid4()}")).status_code == 404


async def test_manager_adds_member_viewer_is_read_only(app, db):
    alice, bob = await login(app, db, "alice"), await login(app, db, "bob")
    ws = await make_workspace(alice)
    base = f"/api/workspaces/{ws['id']}"

    r = await add_member(alice, ws, "Bob", "viewer")
    assert r.status_code == 201 and r.json()["username"] == "bob"

    listed = (await bob.get("/api/workspaces")).json()
    assert [(w["id"], w["role"]) for w in listed] == [(ws["id"], "viewer")]
    assert (await bob.get(f"{base}/members")).status_code == 200

    alice_id = await user_id(alice)
    assert (await add_member(bob, ws, "alice")).status_code == 403
    assert (
        await bob.patch(f"{base}/members/{alice_id}", json={"role": "viewer"})
    ).status_code == 403
    assert (await bob.delete(f"{base}/members/{alice_id}")).status_code == 403
    assert (await bob.delete(base)).status_code == 403
    assert (await alice.get(base)).status_code == 200


async def test_add_member_errors(app, db):
    alice = await login(app, db, "alice")
    ws = await make_workspace(alice)
    assert (await add_member(alice, ws, "alice")).status_code == 409
    assert (await add_member(alice, ws, "nobody")).status_code == 422
    assert (await add_member(alice, ws, "!!")).status_code == 422
    r = await alice.post(
        f"/api/workspaces/{ws['id']}/members", json={"username": "alice", "role": "boss"}
    )
    assert r.status_code == 422


async def test_inactive_user_cannot_be_added(app, db):
    alice = await login(app, db, "alice")
    bob = await auth.create_user(db, "bob", PW)
    bob.is_active = False
    await db.commit()
    ws = await make_workspace(alice)
    assert (await add_member(alice, ws, "bob")).status_code == 422


async def test_change_role_and_promoted_member_can_manage(app, db):
    alice, bob = await login(app, db, "alice"), await login(app, db, "bob")
    ws = await make_workspace(alice)
    base = f"/api/workspaces/{ws['id']}"
    await add_member(alice, ws, "bob", "viewer")

    r = await alice.patch(f"{base}/members/{await user_id(bob)}", json={"role": "manager"})
    assert r.status_code == 204
    assert (await bob.get(base)).json()["role"] == "manager"
    assert (await add_member(bob, ws, "alice")).status_code == 409  # bob may manage now

    assert (
        await alice.patch(f"{base}/members/{uuid.uuid4()}", json={"role": "viewer"})
    ).status_code == 404


async def test_last_manager_is_protected(app, db):
    alice, bob = await login(app, db, "alice"), await login(app, db, "bob")
    ws = await make_workspace(alice)
    base = f"/api/workspaces/{ws['id']}"
    alice_id = await user_id(alice)

    assert (
        await alice.patch(f"{base}/members/{alice_id}", json={"role": "viewer"})
    ).status_code == 409
    assert (await alice.delete(f"{base}/members/{alice_id}")).status_code == 409

    # A second manager lifts the restriction for one of them, but never for the last one.
    await add_member(alice, ws, "bob", "manager")
    assert (await alice.delete(f"{base}/members/{alice_id}")).status_code == 204
    assert (await alice.get(base)).status_code == 404  # removed members lose access
    assert (await bob.delete(f"{base}/members/{await user_id(bob)}")).status_code == 409
    assert (await bob.get(base)).status_code == 200


async def test_remove_viewer(app, db):
    alice, bob = await login(app, db, "alice"), await login(app, db, "bob")
    ws = await make_workspace(alice)
    base = f"/api/workspaces/{ws['id']}"
    await add_member(alice, ws, "bob")
    assert (await alice.delete(f"{base}/members/{await user_id(bob)}")).status_code == 204
    assert (await bob.get(base)).status_code == 404
    assert (await alice.delete(f"{base}/members/{await user_id(bob)}")).status_code == 404


async def test_delete_workspace_removes_it_and_memberships(app, db):
    alice, bob = await login(app, db, "alice"), await login(app, db, "bob")
    ws = await make_workspace(alice)
    await add_member(alice, ws, "bob")
    other = await make_workspace(alice, "Other")

    assert (await alice.delete(f"/api/workspaces/{ws['id']}")).status_code == 204
    assert (await alice.get(f"/api/workspaces/{ws['id']}")).status_code == 404
    assert (await bob.get("/api/workspaces")).json() == []
    assert [w["id"] for w in (await alice.get("/api/workspaces")).json()] == [other["id"]]


async def test_workspaces_are_isolated_per_user(app, db):
    alice, bob = await login(app, db, "alice"), await login(app, db, "bob")
    a, b = await make_workspace(alice, "A"), await make_workspace(bob, "B")
    assert [w["id"] for w in (await alice.get("/api/workspaces")).json()] == [a["id"]]
    assert [w["id"] for w in (await bob.get("/api/workspaces")).json()] == [b["id"]]


async def test_rename_is_manager_only_and_validated(app, db):
    alice, bob = await login(app, db, "alice"), await login(app, db, "bob")
    ws = await make_workspace(alice)
    await add_member(alice, ws, "bob")
    base = f"/api/workspaces/{ws['id']}"

    r = await alice.patch(base, json={"name": "  Renamed "})
    assert r.status_code == 200 and r.json() == {**ws, "name": "Renamed"}
    assert (await bob.get(base)).json()["name"] == "Renamed"

    assert (await alice.patch(base, json={"name": "  "})).status_code == 422
    assert (await bob.patch(base, json={"name": "Nope"})).status_code == 403
    carol = await login(app, db, "carol")
    assert (await carol.patch(base, json={"name": "Nope"})).status_code == 404
    assert (await alice.get(base)).json()["name"] == "Renamed"

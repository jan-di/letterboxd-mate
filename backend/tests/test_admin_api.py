from datetime import UTC, datetime, timedelta

from httpx import AsyncClient
from test_workspaces_api import PW, login, make_workspace

from letterboxd_mate.models import LetterboxdUser, WorkspaceLetterboxdUser
from letterboxd_mate.services import auth


async def admin_login(app, db, name="root") -> AsyncClient:
    await auth.create_user(db, name, PW, is_admin=True)
    await db.commit()
    return await login(app, db, name)


async def seed(db, ws_id=None):
    now = datetime.now(UTC)
    db.add_all(
        [
            LetterboxdUser(id="A1", username="alice", display_name="Alice A", fetched_at=now),
            LetterboxdUser(
                id="B2",
                username="bob_b",
                display_name="Bob",
                fetched_at=now - timedelta(days=30),
            ),
        ]
    )
    await db.flush()
    if ws_id:
        db.add(WorkspaceLetterboxdUser(workspace_id=ws_id, letterboxd_id="A1"))
    await db.commit()


async def test_admin_routes_require_admin(app, client, db):
    for path in ("/api/admin/cache", "/api/admin/cache/letterboxd-users"):
        assert (await client.get(path)).status_code == 401
    user = await login(app, db, "normal")
    for path in ("/api/admin/cache", "/api/admin/cache/letterboxd-users"):
        r = await user.get(path)
        assert r.status_code == 403
        assert r.json()["detail"] == "Requires admin rights."


async def test_cache_kinds(app, db):
    await seed(db)
    admin = await admin_login(app, db)
    r = await admin.get("/api/admin/cache")
    assert r.status_code == 200
    assert r.json() == [
        {
            "kind": "letterboxd-users",
            "label": "Letterboxd member profiles",
            "count": 2,
            "ttl_seconds": 7 * 86400,
        },
        {
            "kind": "kinoheld-cinemas",
            "label": "Kinoheld cinemas",
            "count": 0,
            "ttl_seconds": 30 * 86400,
        },
        {
            "kind": "letterboxd-lists",
            "label": "Letterboxd lists",
            "count": 0,
            "ttl_seconds": 86400,
        },
    ]


async def test_browse_letterboxd_users(app, db):
    owner = await login(app, db, "owner")
    ws = await make_workspace(owner)
    await seed(db, ws["id"])
    admin = await admin_login(app, db)

    r = await admin.get("/api/admin/cache/letterboxd-users")
    body = r.json()
    assert body["total"] == 2
    alice, bob = body["items"]  # ordered by username
    assert (alice["id"], alice["workspace_count"], alice["stale"]) == ("A1", 1, False)
    assert (bob["id"], bob["workspace_count"], bob["stale"]) == ("B2", 0, True)
    assert "workspace" not in str(alice).replace("workspace_count", "")  # never which workspaces

    # Search is case-insensitive over username, display name and id; wildcards are literal.
    for q, expected in [("ALI", ["A1"]), ("bob", ["B2"]), ("b2", ["B2"]), ("%", []), ("_", ["B2"])]:
        r = await admin.get("/api/admin/cache/letterboxd-users", params={"q": q})
        assert [i["id"] for i in r.json()["items"]] == expected, q

    # Pagination: total counts all matches, items only the page.
    r = await admin.get("/api/admin/cache/letterboxd-users", params={"limit": 1, "offset": 1})
    assert r.json()["total"] == 2
    assert [i["id"] for i in r.json()["items"]] == ["B2"]
    assert (await admin.get("/api/admin/cache/letterboxd-users?limit=0")).status_code == 422


async def test_admin_area_is_read_only(app, db):
    admin = await admin_login(app, db)
    r = await admin.delete("/api/admin/cache/letterboxd-users/A1")
    assert r.status_code in (404, 405)

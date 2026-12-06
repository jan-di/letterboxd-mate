from datetime import UTC, datetime, timedelta

from httpx import AsyncClient
from sqlalchemy import text
from test_sets_api import PW, login, make_set

from letterboxd_mate.models import (
    LetterboxdActivity,
    LetterboxdActivitySync,
    LetterboxdFilm,
    LetterboxdFilmStats,
    LetterboxdRanking,
    LetterboxdUnwatched,
    LetterboxdUser,
    SetLetterboxdUser,
)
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
        db.add(SetLetterboxdUser(set_id=ws_id, letterboxd_id="A1"))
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
        {
            "kind": "letterboxd-films",
            "label": "Letterboxd films",
            "count": 0,
            "ttl_seconds": 30 * 86400,
        },
        {
            "kind": "letterboxd-film-stats",
            "label": "Letterboxd film statistics",
            "count": 0,
            "ttl_seconds": 86400,
        },
        {
            "kind": "letterboxd-activity",
            "label": "Letterboxd member activity",
            "count": 0,
            "ttl_seconds": 60,
        },
        {
            "kind": "letterboxd-rankings",
            "label": "Letterboxd rankings",
            "count": 0,
            "ttl_seconds": 3600,
        },
        {
            "kind": "letterboxd-unwatched",
            "label": "Letterboxd next unwatched",
            "count": 0,
            "ttl_seconds": 600,
        },
        {
            "kind": "letterboxd-watchlists",
            "label": "Letterboxd watchlists",
            "count": 0,
            "ttl_seconds": 6 * 3600,
        },
        {
            "kind": "letterboxd-watched",
            "label": "Letterboxd watched films",
            "count": 0,
            "ttl_seconds": 6 * 3600,
        },
        {
            "kind": "kinoheld-programs",
            "label": "Kinoheld programs",
            "count": 0,
            "ttl_seconds": 6 * 3600,
        },
        {
            "kind": "kinoheld-matches",
            "label": "Kinoheld film matches",
            "count": 0,
            "ttl_seconds": 7 * 86400,
        },
    ]


async def test_browse_letterboxd_users(app, db):
    owner = await login(app, db, "owner")
    ws = await make_set(owner)
    await seed(db, ws["id"])
    admin = await admin_login(app, db)

    r = await admin.get("/api/admin/cache/letterboxd-users")
    body = r.json()
    assert body["total"] == 2
    alice, bob = body["items"]  # ordered by username
    assert (alice["id"], alice["set_count"], alice["stale"]) == ("A1", 1, False)
    assert (bob["id"], bob["set_count"], bob["stale"]) == ("B2", 0, True)
    assert "set" not in str(alice).replace("set_count", "")  # never which sets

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


async def test_task_routes_require_admin(app, client, db):
    for path in ("/api/admin/tasks", "/api/admin/tasks/summary"):
        assert (await client.get(path)).status_code == 401
    user = await login(app, db, "normal")
    for path in ("/api/admin/tasks", "/api/admin/tasks/summary"):
        assert (await user.get(path)).status_code == 403


async def test_task_browser(app, db):
    from letterboxd_mate.services import tasks as svc

    await svc.enqueue(db, "cinema.fetch", {"secret": "payload"})
    await svc.enqueue(db, "telegram.send", queue="telegram", throttle_key="c1")
    t = await svc.claim(db)
    await svc.fail(db, t, "kaputt", retry=False)
    await db.commit()
    admin = await admin_login(app, db)

    r = await admin.get("/api/admin/tasks/summary")
    assert r.json() == {
        "counts": {"pending": 1, "running": 0, "done": 0, "failed": 1},
        "queues": ["default", "telegram"],
        "worker": None,  # never started
    }
    r = await admin.get("/api/admin/tasks")
    body = r.json()
    assert body["total"] == 2
    assert all("payload" not in i and "set_id" not in i for i in body["items"])
    assert {i["type"] for i in body["items"]} == {"cinema.fetch", "telegram.send"}

    r = await admin.get("/api/admin/tasks", params={"status": "failed"})
    (item,) = r.json()["items"]
    assert (item["error"], item["attempts"], item["max_attempts"]) == ("kaputt", 1, 3)
    r = await admin.get("/api/admin/tasks", params={"queue": "telegram"})
    assert [i["type"] for i in r.json()["items"]] == ["telegram.send"]
    r = await admin.get("/api/admin/tasks", params={"type": "FETCH"})
    assert [i["type"] for i in r.json()["items"]] == ["cinema.fetch"]
    r = await admin.get("/api/admin/tasks", params={"limit": 1, "offset": 1})
    assert r.json()["total"] == 2 and len(r.json()["items"]) == 1
    assert (await admin.get("/api/admin/tasks", params={"status": "bogus"})).status_code == 422


async def test_worker_status(app, db):
    from letterboxd_mate.services import tasks as svc

    admin = await admin_login(app, db)
    started = datetime.now(UTC) - timedelta(hours=1)
    await svc.beat(db, started, "cinema.fetch")
    await db.commit()
    worker = (await admin.get("/api/admin/tasks/summary")).json()["worker"]
    assert worker["alive"] is True
    assert worker["current_task"] == "cinema.fetch"
    assert worker["started_at"].startswith(started.strftime("%Y-%m-%dT%H:%M"))

    await db.execute(text("UPDATE worker_heartbeat SET last_seen = now() - interval '2 minutes'"))
    await db.commit()
    assert (await admin.get("/api/admin/tasks/summary")).json()["worker"]["alive"] is False


async def test_browse_tracking_caches(app, db):
    now = datetime.now(UTC)
    db.add_all(
        [
            LetterboxdFilm(id="f1", name="Heat", release_year=1995, fetched_at=now),
            LetterboxdRanking(key="list:l1", film_ids=["f1", "f2"], version="3", fetched_at=now),
            LetterboxdRanking(
                key="films:popularity:100",
                film_ids=["f1"],
                fetched_at=now - timedelta(hours=2),
            ),
            LetterboxdUnwatched(source="list:l1", letterboxd_id="A1", film_id=None, fetched_at=now),
        ]
    )
    await db.commit()
    admin = await admin_login(app, db)

    films = (await admin.get("/api/admin/cache/letterboxd-films?q=hea")).json()
    assert films["total"] == 1
    assert films["items"][0]["summary"] == "Heat (1995)"
    assert films["items"][0]["set_count"] is None

    ranks = (await admin.get("/api/admin/cache/letterboxd-rankings")).json()
    by_key = {i["key"]: i for i in ranks["items"]}
    assert by_key["list:l1"]["summary"] == "2 films, version 3"
    assert by_key["list:l1"]["stale"] is False
    assert by_key["films:popularity:100"]["stale"] is True  # older than 1 hour

    unwatched = (await admin.get("/api/admin/cache/letterboxd-unwatched?q=A1")).json()
    assert unwatched["items"][0]["key"] == "list:l1 A1"
    assert unwatched["items"][0]["summary"] == "has seen all"


async def test_browse_activity_caches(app, db):
    now = datetime.now(UTC)
    db.add_all(
        [
            LetterboxdFilmStats(
                film_id="f1",
                rating=3.84,
                watches=10,
                likes=2,
                reviews=1,
                histogram=[1],
                fetched_at=now,
            ),
            LetterboxdActivitySync(member_id="A1", newest_at=now, fetched_at=now),
            LetterboxdActivity(
                member_id="A1", when_created=now, type="like", film_id="f1", data={}
            ),
        ]
    )
    await db.commit()
    admin = await admin_login(app, db)

    stats = (await admin.get("/api/admin/cache/letterboxd-film-stats")).json()
    assert stats["items"][0]["summary"] == "average 3.8, 10 watches, 2 likes, 1 reviews"
    act = (await admin.get("/api/admin/cache/letterboxd-activity?q=a1")).json()
    assert act["items"][0]["key"] == "A1"
    assert act["items"][0]["summary"].startswith("1 items, newest ")


async def test_admin_lists_users(app, client, db):
    admin = await admin_login(app, db)
    r = await admin.get("/api/admin/users")
    assert r.status_code == 200
    assert [(u["username"], u["is_admin"]) for u in r.json()] == [("root", True)]
    assert "password_hash" not in r.json()[0]

    assert (await client.get("/api/admin/users")).status_code == 401


async def test_admin_creates_invites_for_users_or_admins(app, client, db):
    admin = await admin_login(app, db)
    headers = {"X-Mate-CSRF": "1"}

    for want_admin in (False, True):
        body = {"note": "x", "is_admin": want_admin} if want_admin else {"note": "x"}
        r = await admin.post("/api/admin/invites", json=body, headers=headers)
        assert r.status_code == 201
        assert r.json()["is_admin"] is want_admin
        token = r.json()["url"].split("token=")[1]
        reg = await client.post(
            "/api/auth/register",
            json={"token": token, "username": f"new{int(want_admin)}", "password": PW},
        )
        assert reg.status_code == 201
        assert (await client.get("/api/auth/me")).json()["is_admin"] is want_admin
        await client.post("/api/auth/logout", headers=headers)


async def test_creating_invites_requires_admin(app, client, db):
    await auth.create_user(db, "plain", PW)
    await db.commit()
    user = await login(app, db, "plain")
    r = await user.post("/api/admin/invites", json={}, headers={"X-Mate-CSRF": "1"})
    assert r.status_code == 403

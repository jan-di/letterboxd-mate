import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from test_sets_api import add_member, login, make_set

from letterboxd_mate import worker as w
from letterboxd_mate.messaging.types import NextUnwatched, SourceRef, UserRef
from letterboxd_mate.models import Message
from letterboxd_mate.services import messages as svc


def data(n: int) -> NextUnwatched:
    return NextUnwatched(
        user=UserRef(id=f"U{n}", username=f"user{n}", display_name=f"User {n}"),
        source=SourceRef(kind="list", name="L", url="https://boxd.it/L"),
        rank=n,
    )


async def seed(db, ws_id, count: int, start=None):
    start = start or datetime.now(UTC) - timedelta(hours=count)
    for n in range(count):
        m = await svc.publish(db, uuid.UUID(ws_id), None, data(n))
        m.created_at = start + timedelta(minutes=n)
    await db.commit()


async def test_feed_is_newest_first_and_paginated(app, db):
    owner = await login(app, db, "owner")
    ws = await make_set(owner)
    await seed(db, ws["id"], 5)

    r = await owner.get(f"/api/sets/{ws['id']}/messages?limit=2")
    body = r.json()
    assert [m["payload"]["rank"] for m in body["items"]] == [4, 3]
    assert body["items"][0]["type"] == "next_unwatched" and body["items"][0]["version"] == 1
    assert body["items"][0]["payload"]["user"]["display_name"] == "User 4"

    r = await owner.get(
        f"/api/sets/{ws['id']}/messages", params={"limit": 2, "before": body["next_cursor"]}
    )
    body = r.json()
    assert [m["payload"]["rank"] for m in body["items"]] == [2, 1]
    r = await owner.get(
        f"/api/sets/{ws['id']}/messages", params={"limit": 2, "before": body["next_cursor"]}
    )
    body = r.json()
    assert [m["payload"]["rank"] for m in body["items"]] == [0]
    assert body["next_cursor"] is None


async def test_viewers_read_strangers_do_not(app, db):
    owner = await login(app, db, "owner")
    viewer = await login(app, db, "viewer")
    stranger = await login(app, db, "stranger")
    ws = await make_set(owner)
    assert (await add_member(owner, ws, "viewer")).status_code == 201
    await seed(db, ws["id"], 1)

    assert len((await viewer.get(f"/api/sets/{ws['id']}/messages")).json()["items"]) == 1
    assert (await stranger.get(f"/api/sets/{ws['id']}/messages")).status_code == 404
    assert (await owner.get(f"/api/sets/{ws['id']}/messages?before=junk")).status_code == 422


async def test_feeds_are_per_set(app, db):
    owner = await login(app, db, "owner")
    one = await make_set(owner, "one")
    two = await make_set(owner, "two")
    await seed(db, one["id"], 2)
    assert (await owner.get(f"/api/sets/{two['id']}/messages")).json()["items"] == []


async def test_old_messages_are_purged(settings, app, db):
    owner = await login(app, db, "owner")
    ws = await make_set(owner)
    await seed(db, ws["id"], 2, start=datetime.now(UTC) - timedelta(days=100))
    await seed(db, ws["id"], 1, start=datetime.now(UTC))
    worker = w.Worker(settings, periodic=[w.Periodic("housekeeping.purge_messages", timedelta(1))])
    await worker.schedule_once()
    await worker.run_next()
    left = list(await db.scalars(select(Message).execution_options(populate_existing=True)))
    assert len(left) == 1


async def test_manager_removes_all_test_messages_of_the_set(app, db):
    from sqlalchemy import select

    from letterboxd_mate.models import Message

    alice = await login(app, db, "alice")
    bob = await login(app, db, "bob")
    ws, other = await make_set(alice), await make_set(alice, "Other")
    await add_member(alice, ws, "bob")
    for s, test in ((ws, False), (ws, True), (other, True)):
        db.add(Message(set_id=uuid.UUID(s["id"]), type="x", version=1, payload={}, test=test))
    await db.commit()
    url = f"/api/sets/{ws['id']}/messages/test"

    assert (await bob.delete(url)).status_code == 403
    assert (await alice.delete(url)).status_code == 204
    left = list(await db.scalars(select(Message).execution_options(populate_existing=True)))
    assert sorted((str(m.set_id), m.test) for m in left) == sorted(
        [(ws["id"], False), (other["id"], True)]
    )

import pytest
from test_workspaces_api import add_member, login, make_workspace

from letterboxd_mate.letterboxd import MemberSummary, NotFound, RateLimited, Unavailable
from letterboxd_mate.services.letterboxd_users import parse_profile_url


def member(lid="3LcTz", username="alice", name="Alice A", avatar="https://img/a.jpg"):
    return MemberSummary.model_validate(
        {
            "id": lid,
            "username": username,
            "displayName": name,
            "avatar": {"sizes": [{"width": 144, "height": 144, "url": avatar}]},
        }
    )


class FakeLetterboxd:
    def __init__(self, *members: MemberSummary):
        self.members = {m.id: m for m in members}
        self.calls: list[tuple] = []
        self.error: Exception | None = None

    async def aclose(self):
        pass

    async def get_member(self, lid):
        self.calls.append(("get_member", lid))
        if self.error:
            raise self.error
        if lid not in self.members:
            raise NotFound("nope")
        return self.members[lid]

    async def search_members(self, query, limit=10):
        self.calls.append(("search", query))
        if self.error:
            raise self.error
        return [m for m in self.members.values() if query.lower() in m.username]

    async def member_id_for_username(self, username):
        for m in self.members.values():
            if m.username == username:
                return m.id
        raise NotFound("nope")


@pytest.fixture
def fake(app):
    fake = FakeLetterboxd(member(), member("9ZzZz", "bob", "Bob B", "https://img/b.jpg"))
    app.state.letterboxd = fake
    return fake


def url(ws, path=""):
    return f"/api/workspaces/{ws['id']}/letterboxd-users{path}"


def test_parse_profile_url():
    assert parse_profile_url("https://boxd.it/3LcTz") == ("lid", "3LcTz")
    assert parse_profile_url(" boxd.it/3LcTz ") == ("lid", "3LcTz")
    assert parse_profile_url("https://letterboxd.com/alice/films/") == ("username", "alice")
    assert parse_profile_url("http://www.letterboxd.com/alice") == ("username", "alice")
    from letterboxd_mate.services.letterboxd_users import InvalidInput

    for bad in (
        "https://evil.example/alice",
        "https://letterboxd.com.evil.example/alice",
        "https://boxd.it/",
        "https://boxd.it/a/b",
        "ftp://boxd.it/abc",
        "javascript:alert(1)",
        "alice",
    ):
        with pytest.raises(InvalidInput):
            parse_profile_url(bad)


async def test_add_list_remove_and_cache(app, db, fake):
    alice = await login(app, db, "alice")
    ws = await make_workspace(alice)
    assert (await alice.get(url(ws))).json() == []

    r = await alice.post(url(ws), json={"letterboxd_id": "3LcTz"})
    assert r.status_code == 201
    assert r.json() == {
        "id": "3LcTz",
        "username": "alice",
        "display_name": "Alice A",
        "avatar_url": "https://img/a.jpg",
    }
    assert (await alice.get(url(ws))).json() == [r.json()]

    # duplicate within a workspace
    assert (await alice.post(url(ws), json={"letterboxd_id": "3LcTz"})).status_code == 409
    # the profile is cached: a second workspace does not refetch
    ws2 = await make_workspace(alice, "Other")
    assert (await alice.post(url(ws2), json={"letterboxd_id": "3LcTz"})).status_code == 201
    assert fake.calls.count(("get_member", "3LcTz")) == 1

    assert (await alice.delete(url(ws, "/3LcTz"))).status_code == 204
    assert (await alice.get(url(ws))).json() == []
    assert (await alice.delete(url(ws, "/3LcTz"))).status_code == 404
    assert len((await alice.get(url(ws2))).json()) == 1


async def test_stale_profile_is_refetched_and_falls_back(app, db, fake):
    from datetime import UTC, datetime, timedelta

    from sqlalchemy import update

    from letterboxd_mate.models import LetterboxdUser

    alice = await login(app, db, "alice")
    ws = await make_workspace(alice)
    await alice.post(url(ws), json={"letterboxd_id": "3LcTz"})

    old = datetime.now(UTC) - timedelta(days=8)
    await db.execute(update(LetterboxdUser).values(fetched_at=old))
    await db.commit()
    fake.members["3LcTz"] = member(name="Alice Renamed")
    r = await alice.post(url(ws, "/resolve"), json={"url": "https://boxd.it/3LcTz"})
    assert r.json()["display_name"] == "Alice Renamed"

    # stale again, but Letterboxd is down: serve the cached copy
    await db.execute(update(LetterboxdUser).values(fetched_at=old))
    await db.commit()
    fake.error = Unavailable("down")
    r = await alice.post(url(ws, "/resolve"), json={"url": "https://boxd.it/3LcTz"})
    assert r.status_code == 200 and r.json()["display_name"] == "Alice Renamed"


async def test_resolve_by_url(app, db, fake):
    alice = await login(app, db, "alice")
    ws = await make_workspace(alice)
    for u in ("https://boxd.it/9ZzZz", "https://letterboxd.com/bob/"):
        r = await alice.post(url(ws, "/resolve"), json={"url": u})
        assert r.status_code == 200 and r.json()["username"] == "bob"
    # resolving does not add
    assert (await alice.get(url(ws))).json() == []
    assert (
        await alice.post(url(ws, "/resolve"), json={"url": "https://boxd.it/nope"})
    ).status_code == 404
    assert (
        await alice.post(url(ws, "/resolve"), json={"url": "https://evil.test/x"})
    ).status_code == 422


async def test_search(app, db, fake):
    alice = await login(app, db, "alice")
    ws = await make_workspace(alice)
    r = await alice.get(url(ws, "/search"), params={"q": "bo"})
    assert [m["username"] for m in r.json()] == ["bob"]
    assert (await alice.get(url(ws, "/search"), params={"q": "b"})).status_code == 422

    fake.error = RateLimited()
    assert (await alice.get(url(ws, "/search"), params={"q": "bo"})).status_code == 429
    fake.error = Unavailable("down")
    assert (await alice.get(url(ws, "/search"), params={"q": "bo"})).status_code == 502


async def test_add_unknown_id(app, db, fake):
    alice = await login(app, db, "alice")
    ws = await make_workspace(alice)
    assert (await alice.post(url(ws), json={"letterboxd_id": "nope"})).status_code == 404
    assert (await alice.post(url(ws), json={"letterboxd_id": "../x"})).status_code == 404


async def test_permissions(app, db, fake):
    alice = await login(app, db, "alice")
    bob = await login(app, db, "bob")
    carol = await login(app, db, "carol")
    ws = await make_workspace(alice)
    await add_member(alice, ws, "bob", "viewer")
    await alice.post(url(ws), json={"letterboxd_id": "3LcTz"})

    # viewers may read, but not change or search
    assert len((await bob.get(url(ws))).json()) == 1
    assert (await bob.post(url(ws), json={"letterboxd_id": "9ZzZz"})).status_code == 403
    assert (await bob.delete(url(ws, "/3LcTz"))).status_code == 403
    assert (await bob.get(url(ws, "/search"), params={"q": "bo"})).status_code == 403
    assert (
        await bob.post(url(ws, "/resolve"), json={"url": "https://boxd.it/3LcTz"})
    ).status_code == 403
    # non-members see nothing
    assert (await carol.get(url(ws))).status_code == 404


async def test_not_configured(app, db):
    app.state.letterboxd = None
    alice = await login(app, db, "alice")
    ws = await make_workspace(alice)
    assert (await alice.get(url(ws, "/search"), params={"q": "bo"})).status_code == 503
    assert (await alice.get(url(ws))).status_code == 200  # reading needs no API


async def test_deleting_workspace_keeps_cache_but_drops_links(app, db, fake):
    alice = await login(app, db, "alice")
    ws = await make_workspace(alice)
    await alice.post(url(ws), json={"letterboxd_id": "3LcTz"})
    assert (await alice.delete(f"/api/workspaces/{ws['id']}")).status_code == 204
    ws2 = await make_workspace(alice)
    assert (await alice.get(url(ws2))).json() == []

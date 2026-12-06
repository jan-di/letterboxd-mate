import uuid
from types import SimpleNamespace

import pytest
from sqlalchemy import select
from telegram import Update
from telegram.error import BadRequest, Forbidden, RetryAfter
from test_sets_api import add_member, login, make_set

from letterboxd_mate import worker as w
from letterboxd_mate.config import Settings
from letterboxd_mate.messaging import telegram_handler, telegram_profile
from letterboxd_mate.messaging.types import NextUnwatched, SourceRef, UserRef
from letterboxd_mate.models import SetChannel, Task, TelegramPairing
from letterboxd_mate.services import messages as messages_svc


class FakeBot:
    """Stands in for telegram.Bot: records what is sent."""

    def __init__(self):
        self.sent: list[tuple[str, dict]] = []
        self.updates: list[Update] = []
        self.fail: Exception | None = None
        self.fail_photo: Exception | None = None
        self.fail_after: int | None = None  # fail every send once this many succeeded

    async def get_me(self):
        return SimpleNamespace(username="mate_bot")

    async def _record(self, kind, kw):
        if self.fail:
            raise self.fail
        if self.fail_after is not None and len(self.sent) >= self.fail_after:
            raise Forbidden("blocked")
        self.sent.append((kind, kw))

    async def send_message(self, **kw):
        await self._record("text", kw)

    async def send_photo(self, **kw):
        if self.fail_photo:
            raise self.fail_photo
        await self._record("photo", kw)

    async def get_updates(self, offset=None, **kw):
        updates = [u for u in self.updates if offset is None or u.update_id >= offset]
        return updates


def start_update(update_id: int, chat: dict, text: str, language_code: str | None = None) -> Update:
    message = {"message_id": 1, "date": 0, "chat": chat, "text": text}
    if language_code:
        message["from"] = {
            "id": 1,
            "is_bot": False,
            "first_name": "Ann",
            "language_code": language_code,
        }
    return Update.de_json({"update_id": update_id, "message": message})


PRIVATE = {"id": 4711, "type": "private", "first_name": "Ann", "last_name": "B"}
GROUP = {"id": -1002, "type": "supergroup", "title": "Movie club"}


@pytest.fixture
def bot(app):
    bot = FakeBot()
    app.state.telegram = bot
    return bot


@pytest.fixture
def worker(app, settings, bot):
    wk = w.Worker(settings, periodic=[], action_schedules=[])
    wk.ctx.telegram = bot
    return wk


async def pair(
    owner,
    ws,
    worker,
    bot,
    chat=PRIVATE,
    kind="private",
    update_id=1,
    language_code=None,
    enable=True,
):
    """Connect `chat` to the set the way a person would; returns the pairing response. A paired
    channel starts disabled; unless `enable` is False it is switched on, as the web UI does."""
    r = await owner.post(f"/api/sets/{ws['id']}/channels/telegram/pairings", json={"chat": kind})
    assert r.status_code == 201, r.text
    pairing = r.json()
    bot.updates = [start_update(update_id, chat, pairing["command"], language_code)]
    await worker.pair_once(bot, None, poll_timeout=0)
    if enable:
        base = f"/api/sets/{ws['id']}/channels"
        for c in (await owner.get(base)).json()["items"]:
            if not c["enabled"]:
                assert (
                    await owner.patch(f"{base}/{c['id']}", json={"enabled": True})
                ).status_code == 200
    return pairing


async def test_paired_channel_starts_disabled(app, db, bot, worker):
    owner = await login(app, db, "owner")
    ws = await make_set(owner)
    await pair(owner, ws, worker, bot, enable=False)
    (channel,) = (await owner.get(f"/api/sets/{ws['id']}/channels")).json()["items"]
    assert channel["enabled"] is False


async def test_pairing_flow_private(app, db, bot, worker):
    owner = await login(app, db, "owner")
    ws = await make_set(owner, "Movie night")
    base = f"/api/sets/{ws['id']}/channels"

    r = await owner.get(base)
    assert r.json() == {"telegram_configured": True, "items": []}

    r = await owner.post(f"{base}/telegram/pairings", json={"chat": "private"})
    pairing = r.json()
    code = pairing["command"].removeprefix("/pair ")
    assert pairing["url"] == f"https://t.me/mate_bot?start={code}"
    assert pairing["bot_username"] == "mate_bot"
    st = (await owner.get(f"{base}/telegram/pairings/{pairing['id']}")).json()
    assert st["status"] == "waiting" and st["channel"] is None

    # The code is only stored hashed.
    row = await db.scalar(select(TelegramPairing))
    assert code not in row.code_hash and row.code_hash != code

    bot.updates = [start_update(7, PRIVATE, pairing["command"])]
    assert await worker.pair_once(bot, None, poll_timeout=0) == 8

    # The bot confirmed in the chat, and only then was the channel created.
    (kind, sent) = bot.sent[0]
    assert kind == "text" and sent["chat_id"] == 4711 and "Movie night" in sent["text"]
    st = (await owner.get(f"{base}/telegram/pairings/{pairing['id']}")).json()
    assert st["status"] == "done"
    assert st["channel"]["title"] == "Ann B" and st["channel"]["chat_type"] == "private"
    items = (await owner.get(base)).json()["items"]
    assert [i["type"] for i in items] == ["telegram"]
    assert "destination" not in items[0]
    assert items[0]["last_attempt_at"] is None and items[0]["last_ok"] is None

    # A code is single use.
    bot.sent.clear()
    await worker.pair_once(bot, None, poll_timeout=0)
    assert "invalid or has expired" in bot.sent[0][1]["text"]
    assert len((await owner.get(base)).json()["items"]) == 1


async def test_pairing_group_link_and_command_with_bot_name(app, db, bot, worker):
    owner = await login(app, db, "owner")
    ws = await make_set(owner)
    r = await owner.post(f"/api/sets/{ws['id']}/channels/telegram/pairings", json={"chat": "group"})
    pairing = r.json()
    code = pairing["command"].removeprefix("/pair@mate_bot ")
    assert pairing["url"] == f"https://t.me/mate_bot?startgroup={code}"
    assert pairing["command"] == f"/pair@mate_bot {code}"  # addressed: other bots may listen
    bot.updates = [start_update(1, GROUP, pairing["command"])]
    await worker.pair_once(bot, None, poll_timeout=0)
    ch = (await owner.get(f"/api/sets/{ws['id']}/channels")).json()["items"][0]
    assert ch["title"] == "Movie club" and ch["chat_type"] == "supergroup"


async def test_pairing_same_chat_twice_keeps_one_channel(app, db, bot, worker):
    owner = await login(app, db, "owner")
    ws = await make_set(owner)
    await pair(owner, ws, worker, bot)
    await pair(owner, ws, worker, bot, update_id=2)
    assert len(list(await db.scalars(select(SetChannel)))) == 1


async def test_pairing_fails_if_the_bot_cannot_write(app, db, bot, worker):
    owner = await login(app, db, "owner")
    ws = await make_set(owner)
    bot.fail = Forbidden("bot was kicked")
    pairing = await pair(owner, ws, worker, bot, chat=GROUP, kind="group")
    st = (
        await owner.get(f"/api/sets/{ws['id']}/channels/telegram/pairings/{pairing['id']}")
    ).json()
    assert st["status"] == "waiting" and "bot was kicked" in st["error"]
    assert (await owner.get(f"/api/sets/{ws['id']}/channels")).json()["items"] == []

    # Once the bot may write, the same code works.
    bot.fail = None
    await worker.pair_once(bot, None, poll_timeout=0)
    st = (
        await owner.get(f"/api/sets/{ws['id']}/channels/telegram/pairings/{pairing['id']}")
    ).json()
    assert st["status"] == "done"


async def test_wrong_and_expired_codes_get_an_answer(app, db, bot, worker):
    owner = await login(app, db, "owner")
    ws = await make_set(owner)
    r = await owner.post(
        f"/api/sets/{ws['id']}/channels/telegram/pairings", json={"chat": "private"}
    )
    pairing = r.json()
    bot.updates = [start_update(1, PRIVATE, "/pair nonsense"), start_update(2, PRIVATE, "hello")]
    await worker.pair_once(bot, None, poll_timeout=0)
    assert [sent["text"] for _, sent in bot.sent] == [
        "❌ That code is invalid or has expired\\. Create a new one in the set settings\\."
    ]

    bot.sent.clear()
    row = await db.scalar(select(TelegramPairing))
    row.expires_at = row.created_at
    await db.commit()
    bot.updates = [start_update(4, PRIVATE, pairing["command"])]
    await worker.pair_once(bot, None, poll_timeout=0)
    assert "invalid or has expired" in bot.sent[0][1]["text"]
    st = (
        await owner.get(f"/api/sets/{ws['id']}/channels/telegram/pairings/{pairing['id']}")
    ).json()
    assert st["status"] == "expired"


async def test_start_answers_and_does_not_pair(app, db, bot, worker):
    owner = await login(app, db, "owner")
    ws = await make_set(owner, "Movie night")
    bot.updates = [start_update(1, PRIVATE, "/start")]
    await worker.pair_once(bot, None, poll_timeout=0)
    (_, sent) = bot.sent[0]
    assert sent["chat_id"] == 4711 and "not connected" in sent["text"] and "/pair" in sent["text"]
    assert (await owner.get(f"/api/sets/{ws['id']}/channels")).json()["items"] == []

    # Once connected it says to which set.
    await pair(owner, ws, worker, bot, update_id=2)
    bot.sent.clear()
    bot.updates = [start_update(3, PRIVATE, "/start")]
    await worker.pair_once(bot, None, poll_timeout=0)
    assert "Movie night" in bot.sent[0][1]["text"]


async def test_settings_command_links_to_the_set_settings(app, db, bot, worker):
    owner = await login(app, db, "owner")
    ws = await make_set(owner, "Movie night")
    bot.updates = [start_update(1, PRIVATE, "/settings")]
    await worker.pair_once(bot, None, poll_timeout=0)
    assert "not connected" in bot.sent[-1][1]["text"]  # nothing to manage yet

    await pair(owner, ws, worker, bot, update_id=2)
    bot.sent.clear()
    bot.updates = [start_update(3, PRIVATE, "/settings")]
    await worker.pair_once(bot, None, poll_timeout=0)
    assert bot.sent[0][1]["text"] == (
        f"[⚙️ Manage Movie night](http://test/sets/{ws['id']}/settings)"
    )

    # In a group only the command addressed to this bot is answered.
    await pair(owner, ws, worker, bot, chat=GROUP, kind="group", update_id=4)
    bot.sent.clear()
    bot.updates = [
        start_update(5, GROUP, "/settings"),
        start_update(6, GROUP, "/settings@other_bot"),
        start_update(7, GROUP, "/settings@mate_bot"),
    ]
    await worker.pair_once(bot, None, poll_timeout=0)
    assert len(bot.sent) == 1 and bot.sent[0][1]["chat_id"] == -1002


async def test_pair_without_code_explains(app, db, bot, worker):
    bot.updates = [start_update(1, PRIVATE, "/pair")]
    await worker.pair_once(bot, None, poll_timeout=0)
    assert "/pair <code>" in bot.sent[0][1]["text"]


async def test_start_button_link_pairs(app, db, bot, worker):
    """The link of the dialog makes Telegram send `/start <code>`."""
    owner = await login(app, db, "owner")
    ws = await make_set(owner)
    r = await owner.post(
        f"/api/sets/{ws['id']}/channels/telegram/pairings", json={"chat": "private"}
    )
    code = r.json()["command"].removeprefix("/pair ")
    bot.updates = [start_update(1, PRIVATE, f"/start {code}")]
    await worker.pair_once(bot, None, poll_timeout=0)
    assert len((await owner.get(f"/api/sets/{ws['id']}/channels")).json()["items"]) == 1


async def test_groups_only_hear_commands_addressed_to_this_bot(app, db, bot, worker):
    bot.updates = [
        start_update(1, GROUP, "/start"),  # every bot of the group gets this: stay quiet
        start_update(2, GROUP, "/start@other_bot"),
        start_update(3, GROUP, "/pair@other_bot whatever"),
        start_update(4, GROUP, "/start@Mate_Bot"),  # names are case insensitive
    ]
    await worker.pair_once(bot, None, poll_timeout=0)
    assert len(bot.sent) == 1 and bot.sent[0][1]["chat_id"] == -1002


async def test_pairing_belongs_to_its_set(app, db, bot, worker):
    owner = await login(app, db, "owner")
    other = await login(app, db, "other")
    ws, ws2 = await make_set(owner), await make_set(other)
    r = await owner.post(
        f"/api/sets/{ws['id']}/channels/telegram/pairings", json={"chat": "private"}
    )
    r = await other.get(f"/api/sets/{ws2['id']}/channels/telegram/pairings/{r.json()['id']}")
    assert r.status_code == 404


async def test_roles(app, db, bot, worker):
    owner = await login(app, db, "owner")
    viewer = await login(app, db, "viewer")
    stranger = await login(app, db, "stranger")
    ws = await make_set(owner)
    assert (await add_member(owner, ws, "viewer")).status_code == 201
    await pair(owner, ws, worker, bot)
    base = f"/api/sets/{ws['id']}/channels"
    channel = (await owner.get(base)).json()["items"][0]

    assert (await viewer.get(base)).status_code == 200
    assert (await stranger.get(base)).status_code == 404
    assert (
        await viewer.post(f"{base}/telegram/pairings", json={"chat": "private"})
    ).status_code == 403
    assert (await viewer.post(f"{base}/{channel['id']}/test")).status_code == 403
    assert (await viewer.delete(f"{base}/{channel['id']}")).status_code == 403
    assert (await stranger.delete(f"{base}/{channel['id']}")).status_code == 404


async def test_not_configured(app, db):
    app.state.telegram = None
    owner = await login(app, db, "owner")
    ws = await make_set(owner)
    base = f"/api/sets/{ws['id']}/channels"
    assert (await owner.get(base)).json()["telegram_configured"] is False
    r = await owner.post(f"{base}/telegram/pairings", json={"chat": "private"})
    assert r.status_code == 503


async def test_test_message(app, db, bot, worker):
    owner = await login(app, db, "owner")
    ws = await make_set(owner, "Movie night")
    await pair(owner, ws, worker, bot)
    base = f"/api/sets/{ws['id']}/channels"
    channel = (await owner.get(base)).json()["items"][0]
    bot.sent.clear()

    assert (await owner.post(f"{base}/{channel['id']}/test")).status_code == 204
    (kind, sent) = bot.sent[0]
    assert kind == "text" and sent["chat_id"] == 4711 and "Test message" in sent["text"]
    assert "Movie night" in sent["text"]
    # It links to the set's settings.
    assert f"[⚙️ Manage Movie night](http://test/sets/{ws['id']}/settings)" in (sent["text"])
    # A second one right away is refused.
    assert (await owner.post(f"{base}/{channel['id']}/test")).status_code == 429

    app.state.channel_tests.clear()
    bot.fail = Forbidden("bot was blocked by the user")
    r = await owner.post(f"{base}/{channel['id']}/test")
    assert r.status_code == 502 and "blocked" in r.json()["detail"]


async def test_delete_channel(app, db, bot, worker):
    owner = await login(app, db, "owner")
    ws = await make_set(owner)
    await pair(owner, ws, worker, bot)
    base = f"/api/sets/{ws['id']}/channels"
    channel = (await owner.get(base)).json()["items"][0]
    assert (await owner.delete(f"{base}/{channel['id']}")).status_code == 204
    assert (await owner.get(base)).json()["items"] == []
    assert (await owner.delete(f"{base}/{channel['id']}")).status_code == 404


# --- delivery ------------------------------------------------------------------------------


def next_unwatched(with_film=True) -> NextUnwatched:
    from letterboxd_mate.messaging.types import ActivityFilm

    return NextUnwatched(
        user=UserRef(id="U1", username="ann", display_name="Ann"),
        source=SourceRef(kind="list", name="L", url="https://boxd.it/L"),
        film=ActivityFilm(
            id="F", name="Heat", url="https://boxd.it/F", poster_url="https://img/p.jpg"
        )
        if with_film
        else None,
        rank=1 if with_film else None,
    )


async def test_message_is_delivered_to_the_telegram_channel(app, db, bot, worker):
    owner = await login(app, db, "owner")
    ws = await make_set(owner)
    await pair(owner, ws, worker, bot)
    bot.sent.clear()

    await messages_svc.publish(db, uuid.UUID(ws["id"]), None, next_unwatched())
    await db.commit()
    (task,) = list(await db.scalars(select(Task)))
    assert task.queue == "telegram" and task.throttle_key == "telegram:4711"

    assert await worker.run_next()
    (kind, sent) = bot.sent[0]
    assert kind == "photo" and sent["chat_id"] == 4711 and sent["photo"] == "https://img/p.jpg"
    assert sent["parse_mode"] == "MarkdownV2" and sent["disable_notification"] is False
    assert sent["caption"].startswith("⏭️ Next for Ann on [L](https://boxd.it/L):")


async def test_photo_falls_back_to_text(app, db, bot, worker):
    owner = await login(app, db, "owner")
    ws = await make_set(owner)
    await pair(owner, ws, worker, bot)
    bot.sent.clear()
    bot.fail_photo = BadRequest("Wrong type of the web page content")
    await messages_svc.publish(db, uuid.UUID(ws["id"]), None, next_unwatched())
    await db.commit()
    await worker.run_next()
    (kind, sent) = bot.sent[0]
    assert kind == "text" and sent["text"].startswith("⏭️ Next for Ann")


async def test_failed_first_part_is_retried_later_parts_are_not(app, db, bot, worker, monkeypatch):
    from datetime import UTC, datetime

    from letterboxd_mate.messaging.types import Activity, ActivityFilm, ReviewRef

    monkeypatch.setattr(telegram_handler, "PART_DELAY_PRIVATE", 0)
    monkeypatch.setattr(telegram_handler, "PART_DELAY_GROUP", 0)
    owner = await login(app, db, "owner")
    ws = await make_set(owner)
    await pair(owner, ws, worker, bot)
    bot.sent.clear()
    activity = Activity(
        kind="review",
        when=datetime.now(UTC),
        user=UserRef(id="U1", username="ann", display_name="Ann"),
        film=ActivityFilm(id="F", name="Heat", url="https://boxd.it/F"),
        review=ReviewRef(text="Fine"),
    )
    await messages_svc.publish(db, uuid.UUID(ws["id"]), None, activity)
    await db.commit()

    bot.fail_after = 0  # the first part fails: the task fails and will be retried
    await worker.run_next()
    (task,) = list(await db.scalars(select(Task).execution_options(populate_existing=True)))
    assert task.status == "pending" and task.attempts == 1 and bot.sent == []

    bot.fail_after = 1  # the review fails after the caption went out: no retry, no duplicate
    task.run_at = task.created_at
    await db.commit()
    worker._cooling.clear()  # (the 3 s per chat throttle)
    await worker.run_next()
    (task,) = list(await db.scalars(select(Task).execution_options(populate_existing=True)))
    assert task.status == "done" and len(bot.sent) == 1


async def test_delivery_to_a_removed_channel_is_dropped(app, db, bot, worker):
    owner = await login(app, db, "owner")
    ws = await make_set(owner)
    await pair(owner, ws, worker, bot)
    bot.sent.clear()
    await messages_svc.publish(db, uuid.UUID(ws["id"]), None, next_unwatched())
    await db.commit()
    channel = (await owner.get(f"/api/sets/{ws['id']}/channels")).json()["items"][0]
    await owner.delete(f"/api/sets/{ws['id']}/channels/{channel['id']}")
    await worker.run_next()
    assert bot.sent == []
    (task,) = list(await db.scalars(select(Task).execution_options(populate_existing=True)))
    assert task.status == "done"


async def test_messages_without_channels_enqueue_nothing(app, db):
    owner = await login(app, db, "owner")
    ws = await make_set(owner)
    await messages_svc.publish(db, uuid.UUID(ws["id"]), None, next_unwatched())
    await db.commit()
    assert list(await db.scalars(select(Task))) == []


async def last_attempt(owner, ws) -> dict:
    items = (await owner.get(f"/api/sets/{ws['id']}/channels")).json()["items"]
    return items[0]


async def test_last_attempt_is_remembered(app, db, bot, worker, monkeypatch):
    monkeypatch.setattr(telegram_handler, "PART_DELAY_PRIVATE", 0)
    monkeypatch.setattr(telegram_handler, "PART_DELAY_GROUP", 0)
    owner = await login(app, db, "owner")
    ws = await make_set(owner)
    await pair(owner, ws, worker, bot)
    base = f"/api/sets/{ws['id']}/channels"
    channel = await last_attempt(owner, ws)

    # A failing delivery is recorded although its task is rolled back for the retry.
    await messages_svc.publish(db, uuid.UUID(ws["id"]), None, next_unwatched())
    await db.commit()
    bot.fail = Forbidden("bot was blocked by the user")
    await worker.run_next()
    channel = await last_attempt(owner, ws)
    assert channel["last_ok"] is False and "blocked" in channel["last_error"]
    assert channel["last_attempt_at"] is not None

    # The retry that works clears the error.
    bot.fail = None
    worker._cooling.clear()
    (task,) = list(await db.scalars(select(Task).execution_options(populate_existing=True)))
    task.run_at = task.created_at
    await db.commit()
    await worker.run_next()
    channel = await last_attempt(owner, ws)
    assert channel["last_ok"] is True and channel["last_error"] is None

    # Test messages count too.
    bot.fail = Forbidden("kicked")
    assert (await owner.post(f"{base}/{channel['id']}/test")).status_code == 502
    channel = await last_attempt(owner, ws)
    assert channel["last_ok"] is False and "kicked" in channel["last_error"]


# --- enabled and Letterboxd users ------------------------------------------------------------


def about(letterboxd_id: str) -> NextUnwatched:
    m = next_unwatched()
    return m.model_copy(update={"user": UserRef(id=letterboxd_id, username="u", display_name="U")})


async def set_with_channel(app, db, bot, worker):
    from test_letterboxd_users_api import FakeLetterboxd, member

    app.state.letterboxd = FakeLetterboxd(
        member("A1", "alice", "Alice"), member("B2", "bob", "Bob")
    )
    owner = await login(app, db, "owner")
    ws = await make_set(owner)
    for lid in ("A1", "B2"):
        r = await owner.post(f"/api/sets/{ws['id']}/letterboxd-users", json={"letterboxd_id": lid})
        assert r.status_code == 201, r.text
    await pair(owner, ws, worker, bot)
    channel = (await owner.get(f"/api/sets/{ws['id']}/channels")).json()["items"][0]
    return owner, ws, channel, f"/api/sets/{ws['id']}/channels/{channel['id']}"


async def deliveries(db, ws, letterboxd_id) -> int:
    before = len(list(await db.scalars(select(Task))))
    await messages_svc.publish(db, uuid.UUID(ws["id"]), None, about(letterboxd_id))
    await db.commit()
    return len(list(await db.scalars(select(Task)))) - before


async def test_new_channel_is_enabled_for_all_users(app, db, bot, worker):
    owner, ws, channel, url = await set_with_channel(app, db, bot, worker)
    assert channel["enabled"] is True and channel["letterboxd_users"] is None


async def test_disabled_channel_gets_nothing(app, db, bot, worker):
    owner, ws, channel, url = await set_with_channel(app, db, bot, worker)
    assert await deliveries(db, ws, "A1") == 1
    r = await owner.patch(url, json={"enabled": False})
    assert r.status_code == 200 and r.json()["enabled"] is False
    assert await deliveries(db, ws, "A1") == 0

    # A delivery enqueued before it was disabled is dropped.
    await owner.patch(url, json={"enabled": True})
    assert await deliveries(db, ws, "B2") == 1
    await owner.patch(url, json={"enabled": False})
    bot.sent.clear()
    await worker.run_next()
    assert bot.sent == []


async def test_restricted_channel_gets_only_its_users(app, db, bot, worker):
    owner, ws, channel, url = await set_with_channel(app, db, bot, worker)
    r = await owner.patch(url, json={"letterboxd_user_ids": ["B2"]})
    assert r.status_code == 200, r.text
    assert [u["id"] for u in r.json()["letterboxd_users"]] == ["B2"]
    assert await deliveries(db, ws, "A1") == 0
    assert await deliveries(db, ws, "B2") == 1

    # Other settings keep the restriction; null releases it.
    r = await owner.patch(url, json={"enabled": True})
    assert [u["id"] for u in r.json()["letterboxd_users"]] == ["B2"]
    r = await owner.patch(url, json={"letterboxd_user_ids": None})
    assert r.json()["letterboxd_users"] is None
    assert await deliveries(db, ws, "A1") == 1


async def test_removed_user_leaves_channel_restricted_to_nobody(app, db, bot, worker):
    owner, ws, channel, url = await set_with_channel(app, db, bot, worker)
    await owner.patch(url, json={"letterboxd_user_ids": ["B2"]})
    r = await owner.delete(f"/api/sets/{ws['id']}/letterboxd-users/B2")
    assert r.status_code == 204
    listed = (await owner.get(f"/api/sets/{ws['id']}/channels")).json()["items"][0]
    assert listed["letterboxd_users"] == []
    assert await deliveries(db, ws, "A1") == 0


async def test_channel_update_validation_and_roles(app, db, bot, worker):
    owner, ws, channel, url = await set_with_channel(app, db, bot, worker)
    viewer = await login(app, db, "viewer")
    await add_member(owner, ws, "viewer")
    assert (await owner.patch(url, json={"letterboxd_user_ids": []})).status_code == 422
    assert (await owner.patch(url, json={"letterboxd_user_ids": ["ZZ"]})).status_code == 422
    assert (await viewer.patch(url, json={"enabled": False})).status_code == 403


async def test_flood_control_is_waited_out(app, db, bot, worker, monkeypatch):
    slept = []

    async def fake_sleep(seconds):
        slept.append(seconds)

    monkeypatch.setattr(telegram_handler.asyncio, "sleep", fake_sleep)
    owner = await login(app, db, "owner")
    ws = await make_set(owner)
    await pair(owner, ws, worker, bot)
    bot.sent.clear()
    flood = [RetryAfter(12), None]  # first send: slow down; then it works

    original = bot._record

    async def record(kind, kw):
        if flood and (err := flood.pop(0)):
            raise err
        await original(kind, kw)

    bot._record = record
    await messages_svc.publish(db, uuid.UUID(ws["id"]), None, next_unwatched())
    await db.commit()
    await worker.run_next()
    assert slept == [13]  # what Telegram asked for, plus a second
    assert len(bot.sent) == 1  # sent once, not twice
    (task,) = list(await db.scalars(select(Task).execution_options(populate_existing=True)))
    assert task.status == "done"


async def test_part_delay_depends_on_chat():
    assert telegram_handler.part_delay("4711") == telegram_handler.PART_DELAY_PRIVATE
    assert telegram_handler.part_delay("-1002") == telegram_handler.PART_DELAY_GROUP


class ProfileBot:
    """Stands in for telegram.Bot: holds the profile and records what is changed."""

    def __init__(self, **have):
        self.calls: list[str] = []
        self.have = {"name": "Old", "short": "", "desc": "", "commands": (), **have}
        self.fail: set[str] = set()

    def _call(self, what: str):
        self.calls.append(what)
        if what in self.fail:
            raise BadRequest("nope")

    async def get_my_name(self):
        return SimpleNamespace(name=self.have["name"])

    async def get_my_short_description(self):
        return SimpleNamespace(short_description=self.have["short"])

    async def get_my_description(self):
        return SimpleNamespace(description=self.have["desc"])

    async def get_my_commands(self):
        return self.have["commands"]

    async def set_my_name(self, name):
        self._call("name")
        self.have["name"] = name

    async def set_my_short_description(self, text):
        self._call("short")
        self.have["short"] = text

    async def set_my_description(self, text):
        self._call("desc")
        self.have["desc"] = text

    async def set_my_commands(self, commands):
        self._call("commands")
        self.have["commands"] = tuple(commands)

    async def set_my_default_administrator_rights(self, rights, for_channels):
        assert rights is None  # none at all
        self._call(f"rights:{for_channels}")

    async def set_my_profile_photo(self, photo):
        self._call("photo")
        assert photo.photo.input_file_content.startswith(b"\x89PNG")


async def test_profile_is_set_completely():
    bot = ProfileBot()
    await telegram_profile.sync_profile(bot, public_url="https://mate.example/", name="Mate")
    assert sorted(bot.calls) == sorted(
        ["name", "rights:False", "rights:True", "commands", "short", "desc", "photo"]
    )
    assert bot.have["name"] == "Mate"
    assert "https://mate.example" in bot.have["desc"]
    assert len(bot.have["short"]) <= 120 and len(bot.have["desc"]) <= 512
    assert [c.command for c in bot.have["commands"]] == ["start", "settings", "pair"]


async def test_profile_only_writes_what_differs():
    bot = ProfileBot(
        name="Mate",
        short=telegram_profile.SHORT_DESCRIPTION,
        desc=telegram_profile.description("https://mate.example"),
        commands=tuple(telegram_profile.COMMANDS),
    )
    await telegram_profile.sync_profile(bot, public_url="https://mate.example", name="Mate")
    assert sorted(bot.calls) == ["photo", "rights:False", "rights:True"]


async def test_profile_failure_of_one_part_does_not_stop_the_others():
    bot = ProfileBot()
    bot.fail = {"commands", "rights:False"}
    await telegram_profile.sync_profile(bot, public_url="http://test", name="Mate")
    assert {"short", "desc", "photo"} <= set(bot.calls)


async def test_worker_syncs_the_profile_on_start(settings):
    wk = w.Worker(
        settings.model_copy(update={"telegram_bot_name": "Mate"}), periodic=[], action_schedules=[]
    )
    wk.ctx.telegram = bot = ProfileBot()
    await wk._sync_bot_profile()
    assert "name" in bot.calls and "photo" in bot.calls
    await wk.aclose()


def test_bot_name_defaults_and_can_be_overridden(monkeypatch):
    monkeypatch.delenv("MATE_TELEGRAM_BOT_NAME", raising=False)

    def name(**kw) -> str:  # ignores a local .env
        return Settings(
            _env_file=None, database_url="postgresql://x/y", password_login=True, **kw
        ).telegram_bot_name

    assert name() == "Letterboxd Mate"
    assert name(telegram_bot_name="Mate") == "Mate"
    assert name(telegram_bot_name=" ") == "Letterboxd Mate"


async def test_channel_language_defaults_to_the_pairing_persons_and_can_be_changed(
    app, db, bot, worker
):
    owner = await login(app, db, "owner")
    ws = await make_set(owner, "Filmabend")
    await pair(owner, ws, worker, bot, language_code="de-DE")
    assert "Verbunden" in bot.sent[-1][1]["text"]
    base = f"/api/sets/{ws['id']}/channels"
    channel = (await owner.get(base)).json()["items"][0]
    assert channel["language"] == "de"

    # Pairing the same chat again keeps the language of the channel.
    await pair(owner, ws, worker, bot, language_code="en", update_id=2)
    assert (await owner.get(base)).json()["items"][0]["language"] == "de"

    url = f"{base}/{channel['id']}"
    bot.sent.clear()
    await owner.post(f"{url}/test")
    assert "Testnachricht" in bot.sent[0][1]["text"]

    r = await owner.patch(url, json={"language": "en"})
    assert r.status_code == 200 and r.json()["language"] == "en"
    app.state.channel_tests.clear()
    bot.sent.clear()
    await owner.post(f"{url}/test")
    assert "Test message" in bot.sent[0][1]["text"]

    assert (await owner.patch(url, json={"language": "fr"})).status_code == 422


async def test_messages_are_delivered_in_the_language_of_the_channel(app, db, bot, worker):
    owner = await login(app, db, "owner")
    ws = await make_set(owner)
    await pair(owner, ws, worker, bot)
    base = f"/api/sets/{ws['id']}/channels"
    channel = (await owner.get(base)).json()["items"][0]
    assert channel["language"] == "en"  # the person has no language: English
    await owner.patch(f"{base}/{channel['id']}", json={"language": "de"})
    bot.sent.clear()

    await messages_svc.publish(db, uuid.UUID(ws["id"]), None, next_unwatched())
    await db.commit()
    assert await worker.run_next()
    assert bot.sent[0][1]["caption"].startswith("⏭️ Als Nächstes für Ann in [L](https://boxd.it/L):")


async def test_unconnected_chat_is_answered_in_the_language_of_the_person(app, db, bot, worker):
    bot.updates = [start_update(1, PRIVATE, "/start", "de")]
    await worker.pair_once(bot, None, poll_timeout=0)
    assert "Hallo" in bot.sent[0][1]["text"]

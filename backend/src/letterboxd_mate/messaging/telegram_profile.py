"""The bot's public profile (docs/spec/worker.md#bot-profile): picture, texts, commands and default
administrator rights, set through the Bot API every time the worker starts, so the profile always
matches the code and the configuration and needs no BotFather steps."""

import logging
from pathlib import Path

from telegram import Bot, BotCommand, InputProfilePhotoStatic
from telegram.error import TelegramError

log = logging.getLogger(__name__)

AVATAR = Path(__file__).resolve().parent.parent / "assets" / "telegram-avatar.png"

# Telegram's limits: 120 characters (profile page, share previews), 512 (empty chat), 64 (name).
SHORT_DESCRIPTION = "Your Letterboxd companion: cinema program and film updates in this chat."

COMMANDS = [
    BotCommand("start", "What this bot is and whether this chat is connected"),
    BotCommand("settings", "Open the settings to manage this chat's workspace"),
    BotCommand("pair", "Connect this chat with a pairing code: /pair <code>"),
]


def description(public_url: str) -> str:
    return (
        "Letterboxd Mate sends cinema program and Letterboxd activity to this chat.\n\n"
        "To connect this chat, add a Telegram channel in the web app and send the code it "
        "shows here: /pair <code>\n\n"
        f"Web app: {public_url.rstrip('/')}"
    )


async def sync_profile(bot: Bot, *, public_url: str, name: str) -> None:
    """Set the profile. Each part is independent: one that Telegram rejects is logged and does not
    stop the others."""
    steps = [
        ("name", lambda b: _set_name(b, name)),
        ("default administrator rights", _set_rights),
        ("commands", _set_commands),
        ("short description", _set_short_description),
        ("description", lambda b: _set_description(b, public_url)),
        ("profile picture", _set_picture),
    ]
    for what, step in steps:
        try:
            await step(bot)
        except TelegramError as e:
            log.warning("Telegram bot: setting the %s failed: %s", what, e.message)
        except OSError:
            log.exception("Telegram bot: setting the %s failed", what)
    log.info("Telegram bot profile synced")


async def _set_name(bot: Bot, name: str) -> None:
    if (await bot.get_my_name()).name != name:
        await bot.set_my_name(name)


async def _set_short_description(bot: Bot) -> None:
    if (await bot.get_my_short_description()).short_description != SHORT_DESCRIPTION:
        await bot.set_my_short_description(SHORT_DESCRIPTION)


async def _set_description(bot: Bot, public_url: str) -> None:
    text = description(public_url)
    if (await bot.get_my_description()).description != text:
        await bot.set_my_description(text)


async def _set_commands(bot: Bot) -> None:
    if tuple(await bot.get_my_commands()) != tuple(COMMANDS):
        await bot.set_my_commands(COMMANDS)


async def _set_rights(bot: Bot) -> None:
    # Without rights, Telegram's "add to group/channel" suggestion asks for no admin rights at all.
    await bot.set_my_default_administrator_rights(None, for_channels=False)
    await bot.set_my_default_administrator_rights(None, for_channels=True)


async def _set_picture(bot: Bot) -> None:
    await bot.set_my_profile_photo(InputProfilePhotoStatic(AVATAR.read_bytes()))

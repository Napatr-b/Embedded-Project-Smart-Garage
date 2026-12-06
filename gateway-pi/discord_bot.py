"""Discord Bot reaction worker for unknown-face alerts.

This is intentionally separate from the webhook formatter. The webhook can post an
alert, but only a logged-in Bot can receive reaction events and authorize door actions.
"""

from __future__ import annotations

import asyncio
import logging
import queue
import threading
import uuid
from typing import Callable, Dict, Optional, Tuple

from discord_alerts import DiscordConfig, build_embed

log = logging.getLogger("discord_bot")
APPROVE, DECLINE = "✅", "❌"
DoorAction = Callable[[str], Tuple[str, Optional[str]]]


class DiscordBotService:
    """Runs a Discord Bot in its own thread and turns reactions into door requests."""

    def __init__(self, config: DiscordConfig, channel_id: str, on_door_action: DoorAction) -> None:
        self.config = config
        self.channel_id = int(channel_id)
        self.on_door_action = on_door_action
        self._queue: queue.Queue[Tuple[Dict[str, object], str]] = queue.Queue()
        self._alerts: Dict[int, str] = {}
        self._thread: Optional[threading.Thread] = None
        self._bot = None
        self._sender_task = None

    def start(self) -> "DiscordBotService":
        if not self.config.bot_token:
            raise ValueError("DISCORD_BOT_TOKEN is required for reaction controls")
        try:
            import discord
        except ImportError as exc:
            raise RuntimeError("Install discord.py to enable reaction controls") from exc
        intents = discord.Intents.default()
        intents.reactions = True
        intents.members = False
        self._bot = discord.Client(intents=intents)

        @self._bot.event
        async def on_ready() -> None:
            log.info("Discord Bot connected as %s", self._bot.user)
            if self._sender_task is None or self._sender_task.done():
                self._sender_task = self._bot.loop.create_task(self._sender_loop())

        @self._bot.event
        async def on_reaction_add(reaction, user) -> None:
            await self._handle_reaction(reaction, user)

        def run() -> None:
            self._bot.run(self.config.bot_token)

        self._thread = threading.Thread(target=run, name="discord-bot", daemon=True)
        self._thread.start()
        return self

    def stop(self) -> None:
        if self._bot and self._bot.loop.is_running():
            asyncio.run_coroutine_threadsafe(self._bot.close(), self._bot.loop).result(timeout=5)
        if self._thread:
            self._thread.join(timeout=5)

    def enqueue_alert(self, meta: Dict[str, object], image_url: str) -> None:
        if self.config.bot_enabled:
            self._queue.put((meta, image_url))

    async def _sender_loop(self) -> None:
        import discord

        while not self._bot.is_closed():
            try:
                meta, image_url = await asyncio.to_thread(self._queue.get)
                channel = self._bot.get_channel(self.channel_id)
                if channel is None:
                    log.error("Discord channel %s was not found", self.channel_id)
                    continue
                embed = discord.Embed.from_dict(build_embed(meta, image_url, self.config))
                message = await channel.send(embed=embed)
                await message.add_reaction(APPROVE)
                await message.add_reaction(DECLINE)
                self._alerts[message.id] = str(meta.get("event_id", ""))
                log.info("Discord alert %s posted with reactions", message.id)
            except asyncio.CancelledError:
                return
            except Exception:
                log.exception("Discord alert worker failed")

    async def _handle_reaction(self, reaction, user) -> None:
        if getattr(user, "bot", False) or reaction.message.id not in self._alerts:
            return
        if str(reaction.emoji) not in (APPROVE, DECLINE):
            return
        try:
            await reaction.remove(user)
        except Exception:
            log.debug("Could not remove user reaction", exc_info=True)

        if not self.config.user_allowed(str(user.id)):
            await reaction.message.channel.send(
                f"{user.mention} ⛔ ไม่มีสิทธิ์ควบคุมประตูนี้", delete_after=8
            )
            log.warning("Unauthorized reaction: user=%s", user.id)
            return
        if str(reaction.emoji) == DECLINE:
            await reaction.message.channel.send(f"{user.mention} ❌ ไม่เปิดประตู", delete_after=8)
            return

        status, reason = self.on_door_action("open")
        if status in ("accepted", "completed"):
            text = f"{user.mention} ✅ ส่งคำสั่งเปิดประตูแล้ว"
        else:
            text = f"{user.mention} ⚠️ เปิดประตูไม่ได้: {reason or status}"
        await reaction.message.channel.send(text, delete_after=10)


def from_env(config: DiscordConfig, env: Dict[str, str], on_door_action: DoorAction) -> Optional[DiscordBotService]:
    channel_id = env.get("DISCORD_CHANNEL_ID", "").strip()
    if not config.bot_enabled or not channel_id:
        return None
    try:
        int(channel_id)
    except ValueError:
        log.error("DISCORD_CHANNEL_ID must be a numeric Discord channel ID")
        return None
    return DiscordBotService(config, channel_id, on_door_action)

"""Rich Discord webhook alerts for security-relevant face events."""

from __future__ import annotations

import json
import logging
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Dict, FrozenSet, Optional

log = logging.getLogger("discord_alerts")

UNKNOWN_EVENT = "FACE_UNKNOWN"
DEFAULT_USERNAME = "Smart Garage"
DEFAULT_TITLE = "⚠️ พบใบหน้าที่ไม่รู้จัก"
DEFAULT_DESCRIPTION = "กล้องตรวจพบผู้เยี่ยมชมที่ยังไม่ได้ลงทะเบียน"
DENIED_TITLE = "⛔ ไม่มีสิทธิ์ใช้งาน"
DENIED_MESSAGE = "Discord ID ของคุณไม่ได้รับอนุญาตให้ควบคุมประตูนี้"
RED = 15_158_332


@dataclass(frozen=True)
class DiscordConfig:
    webhook_url: str
    dashboard_url: str = ""
    username: str = DEFAULT_USERNAME
    timeout_s: float = 10.0
    cooldown_s: float = 30.0
    bot_token: str = ""
    allowed_user_ids: FrozenSet[str] = frozenset()

    @property
    def enabled(self) -> bool:
        return bool(self.webhook_url)

    @property
    def bot_enabled(self) -> bool:
        """Whether a future Discord interaction worker has credentials configured."""
        return bool(self.bot_token)

    def user_allowed(self, user_id: str) -> bool:
        """Return whether a Discord user may request a door action."""
        return bool(user_id and user_id in self.allowed_user_ids)

    def authorization_response(self, user_id: str, action: str) -> Dict[str, object]:
        """Build an ephemeral interaction response for an authorized or denied user.

        The Discord Bot worker should return this object as the interaction response.
        Keeping the decision here makes the permission policy testable without a live
        Discord connection and prevents the door command from being sent for unknown IDs.
        """
        if self.user_allowed(user_id):
            return {
                "allowed": True,
                "action": action,
                "ephemeral": True,
                "content": "✅ คำสั่งได้รับอนุญาต กำลังส่งคำสั่งไปยัง Gateway",
            }
        log.warning("Unauthorized Discord door action: user=%s action=%s", user_id or "unknown", action)
        return {
            "allowed": False,
            "action": action,
            "ephemeral": True,
            "content": f"{DENIED_TITLE}\n{DENIED_MESSAGE}",
        }


def _text(value: object, fallback: str = "—") -> str:
    """Convert metadata to safe display text without exposing Python None."""
    if value is None:
        return fallback
    result = str(value).strip()
    return result or fallback


def _score_text(value: object) -> str:
    try:
        return f"{float(value):.3f}"
    except (TypeError, ValueError):
        return "ไม่ทราบ"


def _readable_time(value: object) -> str:
    """Format the event time as UTC while retaining invalid input for diagnostics."""
    raw = _text(value, "เวลาจาก Gateway ไม่พร้อมใช้งาน")
    try:
        parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
    except ValueError:
        return raw


def _field(name: str, value: object, inline: bool = True) -> Dict[str, object]:
    return {"name": name, "value": _text(value), "inline": inline}


def _safe_url(value: object) -> str:
    """Only allow web links in Discord's optional dashboard button."""
    url = _text(value, "")
    return url if url.startswith(("https://", "http://")) else ""


def _fragment_url(url: str, fragment: str) -> str:
    """Add a page fragment without breaking an existing query string."""
    parts = urllib.parse.urlsplit(url)
    return urllib.parse.urlunsplit((parts.scheme, parts.netloc, parts.path, parts.query, fragment))


def build_embed(meta: Dict[str, object], image_url: str, config: DiscordConfig) -> Dict[str, object]:
    """Build the visual embed separately so it can be tested without Discord."""
    event_id = _text(meta.get("event_id"), "ไม่มี event id")
    gateway_id = _text(meta.get("gateway_id"), "unknown")
    occurred_at = _text(meta.get("occurred_at"), "")
    embed: Dict[str, object] = {
        "title": DEFAULT_TITLE,
        "description": DEFAULT_DESCRIPTION,
        "color": RED,
        "timestamp": occurred_at,
        "fields": [
            _field("📊 คะแนนการตรวจจับ", _score_text(meta.get("face_score"))),
            _field("🕒 เวลาตรวจพบ", _readable_time(occurred_at)),
            _field("🚪 สถานะประตู", "คงสถานะปิดเพื่อความปลอดภัย"),
            _field("🆔 Event ID", event_id, inline=False),
        ],
        "image": {"url": image_url},
        "thumbnail": {"url": image_url},
        "footer": {"text": f"Smart Garage • Gateway: {gateway_id}"},
    }
    dashboard_url = _safe_url(config.dashboard_url)
    if dashboard_url:
        embed["url"] = dashboard_url
    return embed


def build_payload(meta: Dict[str, object], image_url: str, config: DiscordConfig) -> Dict[str, object]:
    """Build the complete webhook body, including an optional dashboard button."""
    payload: Dict[str, object] = {
        "username": config.username or DEFAULT_USERNAME,
        "allowed_mentions": {"parse": []},
        "embeds": [build_embed(meta, image_url, config)],
    }
    dashboard_url = _safe_url(config.dashboard_url)
    if dashboard_url:
        payload["components"] = [{
            "type": 1,
            "components": [
                {
                    "type": 2,
                    "style": 5,
                    "label": "✅ เปิดประตู",
                    "url": _fragment_url(dashboard_url, "door"),
                },
                {
                    "type": 2,
                    "style": 5,
                    "label": "❌ ไม่เปิดประตู",
                    "url": _fragment_url(dashboard_url, "events"),
                },
            ],
        }]
    return payload


class DiscordAlerts:
    """Best-effort Discord notifications; failures never stop the gateway."""

    def __init__(self, webhook_url: str = "", timeout_s: float = 10.0,
                 dashboard_url: str = "", cooldown_s: float = 30.0,
                 alert_delay_s: float = 3.0,
                 username: str = DEFAULT_USERNAME, bot_token: str = "",
                 allowed_user_ids: FrozenSet[str] = frozenset()) -> None:
        self.config = DiscordConfig(webhook_url.strip(), dashboard_url.strip(), username,
                                    max(1.0, timeout_s), max(0.0, cooldown_s),
                                    bot_token.strip(), allowed_user_ids)
        self.alert_delay_s = max(0.0, alert_delay_s)
        self._sent: set[str] = set()
        self._last_sent_at = -1e9
        self._pending: Dict[str, threading.Timer] = {}
        self._lock = threading.Lock()

    @property
    def enabled(self) -> bool:
        return self.config.enabled

    def _should_send(self, meta: Dict[str, object]) -> bool:
        event_id = _text(meta.get("event_id"), "")
        # Keep this guard strict: a missing/late/corrupted event must never become
        # a Discord "unknown visitor" alert.  A known face is not an unknown face,
        # even if an uploader delivers an old snapshot after the visit changed.
        if (not self.enabled or meta.get("event_type") != UNKNOWN_EVENT
                or not event_id or meta.get("face_name")):
            return False
        if event_id in self._sent:
            log.debug("Skipping duplicate Discord event %s", event_id)
            return False
        if time.monotonic() - self._last_sent_at < self.config.cooldown_s:
            log.warning("Skipping Discord alert during %.1fs cooldown", self.config.cooldown_s)
            return False
        return True

    def cancel_event(self, event_id: str) -> None:
        """Cancel an unknown alert when the same visit is recognised later."""
        event_id = _text(event_id, "")
        if not event_id:
            return
        with self._lock:
            timer = self._pending.pop(event_id, None)
        if timer:
            timer.cancel()
            log.info("Cancelled pending Discord alert for reclassified event %s", event_id)

    def _send_after_delay(self, meta: Dict[str, object], image_url: str) -> None:
        event_id = _text(meta.get("event_id"), "")
        with self._lock:
            self._pending.pop(event_id, None)
        if self._should_send(meta):
            self._post(meta, image_url)

    def _post(self, meta: Dict[str, object], image_url: str) -> None:
        """Post an already validated unknown-face event to Discord."""
        payload = build_payload(meta, image_url, self.config)
        request = urllib.request.Request(
            self.config.webhook_url,
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            method="POST",
            headers={"Content-Type": "application/json", "User-Agent": "smart-garage/1.0"},
        )
        try:
            with urllib.request.urlopen(request, timeout=self.config.timeout_s) as response:
                if response.status not in (200, 204):
                    raise RuntimeError(f"HTTP {response.status}")
            event_id = _text(meta.get("event_id"), "")
            with self._lock:
                self._sent.add(event_id)
                self._last_sent_at = time.monotonic()
            log.info("Discord alert sent for unknown face %s", event_id)
        except (urllib.error.URLError, TimeoutError, OSError, RuntimeError) as exc:
            log.warning("Discord alert failed: %s", exc)

    def on_snapshot_uploaded(self, meta: Dict[str, object], image_url: str) -> None:
        """Send one rich alert after an unknown-face snapshot is uploaded."""
        if not self._should_send(meta):
            return
        event_id = _text(meta.get("event_id"), "")
        timer = threading.Timer(self.alert_delay_s, self._send_after_delay, args=(meta, image_url))
        timer.daemon = True
        with self._lock:
            self._pending[event_id] = timer
        timer.start()


def _float_env(env: Dict[str, str], key: str, default: float) -> float:
    try:
        return float(env.get(key, default))
    except (TypeError, ValueError):
        log.warning("Invalid %s; using %.1f", key, default)
        return default


def from_env(env: Dict[str, str]) -> Optional[DiscordAlerts]:
    """Create an alert sender from gateway environment values, or disable it."""
    webhook = env.get("DISCORD_WEBHOOK_URL", "").strip()
    bot_token = env.get("DISCORD_BOT_TOKEN", "").strip()
    if not webhook and not bot_token:
        return None
    allowed_user_ids = frozenset(
        item.strip()
        for item in env.get("DISCORD_ALLOWED_USER_IDS", "").split(",")
        if item.strip()
    )
    return DiscordAlerts(
        webhook_url=webhook,
        dashboard_url=env.get("DISCORD_DASHBOARD_URL", ""),
        username=env.get("DISCORD_USERNAME", DEFAULT_USERNAME),
        timeout_s=_float_env(env, "DISCORD_TIMEOUT_S", 10.0),
        cooldown_s=_float_env(env, "DISCORD_COOLDOWN_S", 30.0),
        alert_delay_s=_float_env(env, "DISCORD_ALERT_DELAY_S", 3.0),
        bot_token=bot_token,
        allowed_user_ids=allowed_user_ids,
    )

"""Discord webhook alerts for security-relevant face events."""

from __future__ import annotations

import json
import logging
import urllib.error
import urllib.request
from typing import Dict, Optional

log = logging.getLogger("discord_alerts")


class DiscordAlerts:
    """Best-effort Discord notifications; an alert failure must not stop the gateway."""

    def __init__(self, webhook_url: str = "", timeout_s: float = 10.0) -> None:
        self.webhook_url = webhook_url.strip()
        self.timeout_s = timeout_s
        self._sent: set[str] = set()

    @property
    def enabled(self) -> bool:
        return bool(self.webhook_url)

    def on_snapshot_uploaded(self, meta: Dict[str, object], image_url: str) -> None:
        """Send an alert after the private snapshot has been uploaded successfully."""
        if not self.enabled or meta.get("event_type") != "FACE_UNKNOWN":
            return
        event_id = str(meta.get("event_id", ""))
        if event_id and event_id in self._sent:
            return

        payload = {
            "username": "Smart Garage",
            "embeds": [{
                "title": "⚠️ พบใบหน้าที่ไม่รู้จัก",
                "description": "กล้องตรวจพบผู้เยี่ยมชมที่ยังไม่ได้ลงทะเบียน",
                "color": 15158332,
                "timestamp": str(meta.get("occurred_at", "")),
                "image": {"url": image_url},
                "footer": {"text": f"Gateway: {meta.get('gateway_id', 'unknown')}"},
            }],
        }
        request = urllib.request.Request(
            self.webhook_url,
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            method="POST",
            headers={"Content-Type": "application/json", "User-Agent": "smart-garage/1.0"},
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout_s) as response:
                if response.status not in (200, 204):
                    raise RuntimeError(f"HTTP {response.status}")
            if event_id:
                self._sent.add(event_id)
            log.info("Discord alert sent for unknown face %s", event_id or "without event id")
        except (urllib.error.URLError, TimeoutError, OSError, RuntimeError) as exc:
            log.warning("Discord alert failed: %s", exc)


def from_env(env: Dict[str, str]) -> Optional[DiscordAlerts]:
    webhook = env.get("DISCORD_WEBHOOK_URL", "").strip()
    return DiscordAlerts(webhook) if webhook else None

"""Settings and HTTPS calls to the dashboard API on Vercel (/api/parking, /api/snapshot).

The Pi never holds the Supabase secret key: it authenticates to the API with a device token, and the API
writes to Supabase. Settings come from gateway-pi/.env (git-ignored, rubric E5); copy .env.example.
"""

from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Optional, Tuple

from outbox import DROP, RETRY, SENT

HERE = Path(__file__).resolve().parent
DEFAULT_ENV = HERE / ".env"


def load_env(path: Path = DEFAULT_ENV) -> Dict[str, str]:
    """Reads KEY=value lines from gateway-pi/.env. Environment variables with the same name win."""
    values: Dict[str, str] = {}
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            value = value.strip()
            if value[:1] in ('"', "'"):  # quoted: keep everything inside the quotes, '#' included
                value = value[1:].split(value[0], 1)[0]
            else:  # unquoted: "15   # comment" -> "15" (a '#' right after a space starts a comment)
                value = re.split(r"\s+#", value, maxsplit=1)[0].strip()
            values[key.strip()] = value
    values.update({k: v for k, v in os.environ.items() if k in values or k.startswith(("API_", "PARKING_", "VISION_", "MQTT_", "DOOR_", "DISCORD_", "READINGS_", "LDR_", "ULTRASONIC_", "PI_US_"))})
    return values


@dataclass(frozen=True)
class ApiConfig:
    base_url: str  # https://<app>.vercel.app
    token: str  # same value as PARKING_DEVICE_TOKEN in the Vercel project
    gateway_id: str = "garage-01"

    @staticmethod
    def from_env(env: Dict[str, str]) -> "ApiConfig":
        missing = [k for k in ("API_BASE_URL", "API_DEVICE_TOKEN") if not env.get(k)]
        if missing:
            raise SystemExit(f"Set {', '.join(missing)} in gateway-pi/.env (copy .env.example)")
        base = env["API_BASE_URL"].rstrip("/")
        if base.endswith("/api/parking"):
            base = base[: -len("/api/parking")]
        local = base.startswith(("http://127.0.0.1", "http://localhost"))
        if not base.startswith("https://") and not local:
            raise SystemExit("API_BASE_URL must start with https:// (the device token must not travel in clear text)")
        return ApiConfig(base, env["API_DEVICE_TOKEN"], env.get("API_GATEWAY_ID", "garage-01"))

    def url(self, path: str) -> str:
        return self.base_url + path


def post(
    cfg: ApiConfig, path: str, body: bytes, content_type: str,
    headers: Optional[Dict[str, str]] = None, timeout_s: float = 15.0,
) -> Tuple[str, str, Optional[dict]]:
    """POSTs to the API. Returns (SENT | DROP | RETRY, detail, parsed JSON reply or None).

    2xx = done (200 also covers "already stored", i.e. a retry after a lost reply).
    400/409/413/415 can never succeed: DROP. 401, 5xx and network errors: RETRY (fix the token or wait).
    """
    req = urllib.request.Request(
        cfg.url(path), data=body, method="POST",
        headers={"Authorization": f"Bearer {cfg.token}", "Content-Type": content_type, **(headers or {})},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout_s) as resp:
            text = resp.read().decode(errors="replace")
            return SENT, f"HTTP {resp.status}", _json(text)
    except urllib.error.HTTPError as e:
        text = e.read().decode(errors="replace")
        result = DROP if e.code in (400, 409, 413, 415) else RETRY
        return result, f"HTTP {e.code} {text[:200]}", _json(text)
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        return RETRY, f"network: {getattr(e, 'reason', e)}", None


def _json(text: str) -> Optional[dict]:
    try:
        value = json.loads(text)
        return value if isinstance(value, dict) else None
    except ValueError:
        return None


def clock_synced() -> bool:
    """True once systemd-timesyncd has synced the clock (the Pi has no RTC battery by default).
    On machines without systemd-timesyncd (e.g. a laptop) the clock is assumed correct."""
    flag = Path("/run/systemd/timesync/synchronized")
    return flag.exists() or not Path("/run/systemd/timesync").exists()

# Cloud

- Supabase PostgreSQL stores parking events. See the [setup guide](../docs/parking-mvp.md).
- MQTT broker: TBD. It must support TLS (E5) and WebSocket over TLS (WSS) for the browser dashboard.
- LINE Messaging API alerts (M6): TBD. Decide which events trigger an alert (see docs/protocol.md).

Credentials go in a git-ignored `.env` on the Raspberry Pi gateway and in dashboard / Vercel environment variables only. Never commit them.

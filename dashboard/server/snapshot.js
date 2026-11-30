import { timingSafeEqual } from 'node:crypto';
import { normalizeTime } from './parking.js';
import { eventStore } from './supabase.js';

// POST /api/snapshot: one JPEG per face visit from the Raspberry Pi gateway.
// Body = raw JPEG (Content-Type: image/jpeg). Metadata in headers:
//   X-Event-Id, X-Event-Type (FACE_RECOGNIZED | FACE_UNKNOWN), X-Occurred-At, X-Face-Score, X-Face-Name (optional)
// The photo goes to a private Supabase Storage bucket, the event to garage_events, and the reply carries a
// signed https link (imageUrl) valid for 7 days for the dashboard and the LINE alert.
// Same device token as /api/parking (PARKING_DEVICE_TOKEN). Retries with the same X-Event-Id are safe.

const BUCKET = 'snapshots';
const MAX_BYTES = 1_000_000;
const SIGNED_URL_SECONDS = 7 * 24 * 3600;
const id = /^[a-zA-Z0-9_-]{1,128}$/;
const faceName = /^[a-zA-Z0-9_-]{1,64}$/;
const types = new Set(['FACE_RECOGNIZED', 'FACE_UNKNOWN']);

function parseMeta(headers, gatewayId) {
  const eventId = headers['x-event-id'];
  const eventType = headers['x-event-type'];
  const occurredAt = normalizeTime(headers['x-occurred-at']);
  const score = Number(headers['x-face-score']);
  const name = headers['x-face-name'];
  if (typeof eventId !== 'string' || !id.test(eventId) || !types.has(eventType) || !occurredAt ||
      !Number.isFinite(score) || score < -1 || score > 1) return null;
  if (name !== undefined && (eventType !== 'FACE_RECOGNIZED' || !faceName.test(name))) return null;
  return {
    event_id: eventId,
    gateway_id: gatewayId,
    occurred_at: occurredAt,
    event_type: eventType,
    source: 'CAMERA',
    face_name: name ?? null,
    face_score: score,
    // Private bucket, one folder per gateway and day: easy to browse and to clean up old photos.
    image_path: `${gatewayId}/${occurredAt.slice(0, 10)}/${eventId}.jpg`,
  };
}

async function readJpeg(req) {
  const chunks = [];
  let size = 0;
  for await (const chunk of req) {
    size += chunk.length;
    if (size > MAX_BYTES) return 'too_large';
    chunks.push(chunk);
  }
  let body = Buffer.concat(chunks);
  // Some runtimes buffer the request before the handler runs: fall back to req.body then.
  if (!body.length && Buffer.isBuffer(req.body)) body = req.body;
  if (body.length > MAX_BYTES) return 'too_large';
  const isJpeg = body.length > 3 && body[0] === 0xff && body[1] === 0xd8 && body[2] === 0xff;
  return isJpeg ? body : null;
}

export function photoStore(env) {
  const { SUPABASE_URL: url, SUPABASE_SECRET_KEY: key } = env;
  const headers = () => {
    if (!url || !key) throw new Error('Missing Supabase configuration');
    // New sb_secret_ keys go in the apikey header; legacy service_role JWTs also need Authorization.
    return key.startsWith('eyJ') ? { apikey: key, Authorization: `Bearer ${key}` } : { apikey: key };
  };
  const objectUrl = (kind, path) =>
    new URL(`/storage/v1/object/${kind}${BUCKET}/${path.split('/').map(encodeURIComponent).join('/')}`, url);

  return {
    // Returns true when stored now, false when it was already there (a retry).
    async upload(path, jpeg) {
      const response = await fetch(objectUrl('', path), {
        method: 'POST',
        headers: { ...headers(), 'Content-Type': 'image/jpeg', 'x-upsert': 'false' },
        body: jpeg,
        redirect: 'error',
        signal: AbortSignal.timeout(8000),
      });
      if (response.ok) return true;
      const body = await response.json().catch(() => null);
      if (response.status === 409 || String(body?.statusCode) === '409') return false;
      throw new Error(`Supabase Storage upload returned HTTP ${response.status}`);
    },
    async signedUrl(path) {
      const response = await fetch(objectUrl('sign/', path), {
        method: 'POST',
        headers: { ...headers(), 'Content-Type': 'application/json' },
        body: JSON.stringify({ expiresIn: SIGNED_URL_SECONDS }),
        redirect: 'error',
        signal: AbortSignal.timeout(4000),
      });
      if (!response.ok) throw new Error(`Supabase Storage sign returned HTTP ${response.status}`);
      const { signedURL } = await response.json();
      return new URL(`/storage/v1${signedURL}`, url).toString();
    },
  };
}

function mockStores() {
  const photos = new Map();
  const events = new Map();
  return {
    photos: {
      async upload(path, jpeg) {
        if (photos.has(path)) return false;
        photos.set(path, jpeg);
        return true;
      },
      async signedUrl() { return null; },
    },
    events: {
      async insert(event) {
        if (events.has(event.event_id)) return false;
        events.set(event.event_id, event);
        return true;
      },
    },
  };
}

export function snapshotHandler(env, { local = false } = {}) {
  const gatewayId = env.PARKING_GATEWAY_ID || 'garage-01';
  const mock = local && env.PARKING_MOCK === '1' ? mockStores() : null;
  const photos = mock?.photos ?? photoStore(env);
  const events = mock?.events ?? eventStore(env);

  return async (req, res) => {
    res.setHeader('Cache-Control', 'no-store');
    res.setHeader('Content-Type', 'application/json; charset=utf-8');
    const reply = (status, body) => {
      res.statusCode = status;
      res.end(JSON.stringify(body));
    };
    try {
      if (req.method !== 'POST') {
        res.setHeader('Allow', 'POST');
        return reply(405, { error: 'method_not_allowed' });
      }
      if (!env.PARKING_DEVICE_TOKEN) return reply(503, { error: 'device_token_not_configured' });
      const expected = Buffer.from('Bearer ' + env.PARKING_DEVICE_TOKEN);
      const supplied = Buffer.from(req.headers.authorization ?? '');
      if (expected.length !== supplied.length || !timingSafeEqual(expected, supplied)) {
        return reply(401, { error: 'unauthorized' });
      }
      if (req.headers['content-type']?.split(';')[0].trim().toLowerCase() !== 'image/jpeg') {
        return reply(415, { error: 'expected_jpeg' });
      }
      const event = parseMeta(req.headers, gatewayId);
      if (!event) return reply(400, { error: 'invalid_event' });
      const jpeg = await readJpeg(req);
      if (jpeg === 'too_large') return reply(413, { error: 'photo_too_large' });
      if (!jpeg) return reply(400, { error: 'invalid_jpeg' });

      // Photo first, then the row: a retry after a failure in between finishes the job.
      const newPhoto = await photos.upload(event.image_path, jpeg);
      const newEvent = await events.insert(event);
      const imageUrl = await photos.signedUrl(event.image_path);
      return reply(newEvent ? 201 : 200, {
        ok: true, duplicate: !newPhoto && !newEvent, path: event.image_path, imageUrl,
      });
    } catch (error) {
      console.error('Snapshot request failed:', error.message);
      return reply(503, { error: 'storage_unavailable' });
    }
  };
}

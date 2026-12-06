import { timingSafeEqual } from 'node:crypto';
import { normalizeTime } from './parking.js';

// Environment history (rubric M5): the Pi gateway stores one averaged reading every ~2 minutes in
// Supabase `sensor_readings`, and the dashboard reads back the last hours for its chart.
//   POST /api/readings   (device token) one row, same token as /api/parking
//   GET  /api/readings?hours=24   averages per 5-minute bucket: [{t, temperature, humidity, light}]
// Readings are not secret (temperature, humidity, light), so GET needs no login, like GET /api/parking.

const table = 'sensor_readings';
const id = /^[a-zA-Z0-9_-]{1,128}$/;
const BUCKET_MS = 5 * 60 * 1000;
const MAX_HOURS = 48;
const PAGE = 1000; // Supabase returns at most 1000 rows per request by default

const num = (v, min, max) => v === null || (typeof v === 'number' && Number.isFinite(v) && v >= min && v <= max);

export function parseReading(body) {
  const r = body ?? {};
  if (typeof r.reading_id !== 'string' || !id.test(r.reading_id)) return null;
  if (typeof r.node_id !== 'string' || !id.test(r.node_id)) return null;
  if (typeof r.node_boot_id !== 'string' || !id.test(r.node_boot_id)) return null;
  if (!Number.isInteger(r.seq_no) || r.seq_no < 0) return null;
  const sampled = normalizeTime(r.sampled_at);
  if (!sampled) return null;
  const t = r.temperature_c ?? null, h = r.humidity_pct ?? null, l = r.light_raw ?? null;
  if (!num(t, -40, 85) || !num(h, 0, 100) || !(l === null || (Number.isInteger(l) && l >= 0 && l <= 65535)))
    return null;
  return {
    reading_id: r.reading_id, node_id: r.node_id, node_boot_id: r.node_boot_id, seq_no: r.seq_no,
    sampled_at: sampled, temperature_c: t, humidity_pct: h, light_raw: l,
  };
}

// Rows (ascending time) -> one point per 5-minute bucket with the mean of each field.
export function bucket(rows, bucketMs = BUCKET_MS) {
  const out = new Map();
  for (const row of rows) {
    const time = Date.parse(row.sampled_at);
    if (!Number.isFinite(time)) continue;
    const key = Math.floor(time / bucketMs) * bucketMs;
    const b = out.get(key) || { n: { t: 0, h: 0, l: 0 }, s: { t: 0, h: 0, l: 0 } };
    for (const [k, v] of [['t', row.temperature_c], ['h', row.humidity_pct], ['l', row.light_raw]]) {
      if (typeof v === 'number') {
        b.n[k] += 1;
        b.s[k] += v;
      }
    }
    out.set(key, b);
  }
  const mean = (b, k, digits) => (b.n[k] ? +(b.s[k] / b.n[k]).toFixed(digits) : null);
  return [...out.entries()]
    .sort((a, b) => a[0] - b[0])
    .map(([key, b]) => ({
      t: new Date(key + bucketMs / 2).toISOString(),
      temperature: mean(b, 't', 1),
      humidity: mean(b, 'h', 1),
      light: mean(b, 'l', 0),
    }));
}

function readingStore(env) {
  async function request(query, options = {}) {
    const { SUPABASE_URL: url, SUPABASE_SECRET_KEY: key } = env;
    if (!url || !key) throw new Error('Missing Supabase configuration');
    const endpoint = new URL(`/rest/v1/${table}`, url);
    endpoint.search = new URLSearchParams(query).toString();
    const response = await fetch(endpoint, {
      ...options,
      headers: {
        apikey: key,
        [options.method === 'POST' ? 'Content-Profile' : 'Accept-Profile']: 'public',
        ...options.headers,
      },
      redirect: 'error',
      signal: AbortSignal.timeout(6000),
    });
    if (!response.ok) {
      const body = await response.json().catch(() => null);
      const code = typeof body?.code === 'string' && /^(?:PGRST[0-9]{3}|[0-9][A-Z0-9]{4})$/.test(body.code)
        ? body.code : null;
      // PostgreSQL errors can include row contents: log only the status and code.
      throw new Error(`Supabase Data API returned HTTP ${response.status}${code ? ` ${code}` : ''} for ${table}`);
    }
    return response.json();
  }
  return {
    async insert(row) {
      const inserted = await request({ on_conflict: 'reading_id', select: 'reading_id' }, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', Prefer: 'resolution=ignore-duplicates,return=representation' },
        body: JSON.stringify(row),
      });
      return inserted.length > 0;
    },
    async since(iso) {
      const rows = [];
      for (let offset = 0; offset < PAGE * 20; offset += PAGE) {
        const page = await request({
          select: 'sampled_at,temperature_c,humidity_pct,light_raw',
          sampled_at: `gte.${iso}`,
          order: 'sampled_at.asc',
          limit: String(PAGE),
          offset: String(offset),
        });
        rows.push(...page);
        if (page.length < PAGE) break;
      }
      return rows;
    },
  };
}

function mockStore() {
  const rows = [];
  return {
    async insert(row) {
      if (rows.some((r) => r.reading_id === row.reading_id)) return false;
      rows.push(row);
      return true;
    },
    async since(iso) {
      return rows.filter((r) => r.sampled_at >= iso).sort((a, b) => a.sampled_at.localeCompare(b.sampled_at));
    },
  };
}

async function readBody(req) {
  if (req.body !== undefined) {
    return typeof req.body === 'string' || Buffer.isBuffer(req.body) ? JSON.parse(req.body.toString()) : req.body;
  }
  const chunks = [];
  let size = 0;
  for await (const chunk of req) {
    size += chunk.length;
    if (size <= 4096) chunks.push(chunk);
  }
  if (size > 4096) throw new Error('Request too large');
  return JSON.parse(Buffer.concat(chunks).toString());
}

export function readingsHandler(env, { local = false, store: given } = {}) {
  const store = given || (local && env.PARKING_MOCK === '1' ? mockStore() : readingStore(env));

  return async (req, res) => {
    res.setHeader('Content-Type', 'application/json; charset=utf-8');
    const reply = (status, body) => {
      res.statusCode = status;
      res.end(JSON.stringify(body));
    };
    try {
      if (req.method === 'GET') {
        const query = new URL(req.url || '/', 'http://x').searchParams;
        const hours = Math.min(MAX_HOURS, Math.max(1, Number(query.get('hours')) || 24));
        const rows = await store.since(new Date(Date.now() - hours * 3600e3).toISOString());
        // A minute of browser/CDN caching is plenty: new rows arrive every ~2 minutes.
        res.setHeader('Cache-Control', 'public, max-age=60');
        return reply(200, { hours, bucketMinutes: BUCKET_MS / 60000, points: bucket(rows) });
      }
      res.setHeader('Cache-Control', 'no-store');
      if (req.method !== 'POST') {
        res.setHeader('Allow', 'GET, POST');
        return reply(405, { error: 'method_not_allowed' });
      }
      if (!env.PARKING_DEVICE_TOKEN) return reply(503, { error: 'device_token_not_configured' });
      const expected = Buffer.from('Bearer ' + env.PARKING_DEVICE_TOKEN);
      const supplied = Buffer.from(req.headers.authorization ?? '');
      if (expected.length !== supplied.length || !timingSafeEqual(expected, supplied)) {
        return reply(401, { error: 'unauthorized' });
      }
      if (req.headers['content-type']?.split(';')[0].trim().toLowerCase() !== 'application/json') {
        return reply(415, { error: 'expected_json' });
      }
      let row;
      try { row = parseReading(await readBody(req)); } catch { /* invalid JSON */ }
      if (!row) return reply(400, { error: 'invalid_reading' });
      const fresh = await store.insert(row);
      return reply(fresh ? 201 : 200, { ok: true, duplicate: !fresh });
    } catch (error) {
      console.error('Readings request failed:', error.message);
      return reply(503, { error: 'storage_unavailable' });
    }
  };
}

import assert from 'node:assert/strict';
import { createServer } from 'node:http';
import { test } from 'node:test';
import { snapshotHandler } from '../server/snapshot.js';

async function listen(t, handler) {
  const server = createServer(handler);
  await new Promise((resolve) => server.listen(0, '127.0.0.1', resolve));
  t.after(() => server.close());
  return `http://127.0.0.1:${server.address().port}`;
}

const JPEG = Buffer.from([0xff, 0xd8, 0xff, 0xe0, 1, 2, 3, 4, 0xff, 0xd9]);
const EVENT_ID = '7c1e2a4e-0b7a-4c55-9d43-1f0c2a9b8e11';

function fakeSupabase(t, { failUpload = false } = {}) {
  const objects = new Map();
  const rows = new Map();
  return listen(t, async (req, res) => {
    const { pathname } = new URL(req.url, 'http://localhost');
    assert.equal(req.headers.apikey, 'sb_secret_test');
    assert.equal(req.headers.authorization, undefined); // new-style keys: apikey only
    const chunks = [];
    for await (const chunk of req) chunks.push(chunk);
    const body = Buffer.concat(chunks);
    res.setHeader('Content-Type', 'application/json');
    if (pathname.startsWith('/storage/v1/object/sign/snapshots/')) {
      assert.deepEqual(JSON.parse(body), { expiresIn: 604800 });
      const path = pathname.slice('/storage/v1/object/sign/snapshots/'.length);
      return res.end(JSON.stringify({ signedURL: `/object/sign/snapshots/${path}?token=abc` }));
    }
    if (pathname.startsWith('/storage/v1/object/snapshots/')) {
      if (failUpload) { res.statusCode = 500; return res.end('{}'); }
      assert.equal(req.headers['content-type'], 'image/jpeg');
      assert.equal(req.headers['x-upsert'], 'false');
      if (objects.has(pathname)) {
        res.statusCode = 400; // Storage reports an existing object like this
        return res.end(JSON.stringify({ statusCode: '409', error: 'Duplicate' }));
      }
      objects.set(pathname, body);
      return res.end(JSON.stringify({ Key: pathname }));
    }
    if (pathname === '/rest/v1/garage_events') {
      const event = JSON.parse(body);
      const fresh = !rows.has(event.event_id);
      if (fresh) rows.set(event.event_id, event);
      return res.end(JSON.stringify(fresh ? [{ event_id: event.event_id }] : []));
    }
    res.statusCode = 404;
    res.end('{}');
  }).then((url) => ({ url, objects, rows }));
}

function post(base, { token = 'test-token', type = 'image/jpeg', headers = {}, body = JPEG } = {}) {
  return fetch(base + '/api/snapshot', {
    method: 'POST',
    headers: {
      Authorization: 'Bearer ' + token,
      'Content-Type': type,
      'X-Event-Id': EVENT_ID,
      'X-Event-Type': 'FACE_RECOGNIZED',
      'X-Occurred-At': '2026-11-30T05:52:44.474Z',
      'X-Face-Score': '0.512',
      'X-Face-Name': 'patr',
      ...headers,
    },
    body,
  });
}

test('snapshot stores the photo privately, logs the event and returns a signed link; retries are safe', async (t) => {
  const supa = await fakeSupabase(t);
  const env = {
    SUPABASE_URL: supa.url, SUPABASE_SECRET_KEY: 'sb_secret_test',
    PARKING_GATEWAY_ID: 'garage-01', PARKING_DEVICE_TOKEN: 'test-token',
  };
  const api = await listen(t, snapshotHandler(env));

  const first = await post(api);
  assert.equal(first.status, 201);
  const reply = await first.json();
  assert.equal(reply.path, `garage-01/2026-11-30/${EVENT_ID}.jpg`);
  assert.match(reply.imageUrl, new RegExp(`^${supa.url}/storage/v1/object/sign/snapshots/garage-01/2026-11-30/${EVENT_ID}\\.jpg\\?token=abc$`));
  assert.deepEqual([...supa.objects.values()][0], JPEG);
  const row = supa.rows.get(EVENT_ID);
  assert.equal(row.event_type, 'FACE_RECOGNIZED');
  assert.equal(row.source, 'CAMERA');
  assert.equal(row.face_name, 'patr');
  assert.equal(row.face_score, 0.512);
  assert.equal(row.image_path, reply.path);

  const retry = await post(api);
  assert.equal(retry.status, 200);
  assert.equal((await retry.json()).duplicate, true);
  assert.equal(supa.objects.size, 1);
  assert.equal(supa.rows.size, 1);
});

test('snapshot rejects bad requests before touching storage', async (t) => {
  const supa = await fakeSupabase(t);
  const env = { SUPABASE_URL: supa.url, SUPABASE_SECRET_KEY: 'sb_secret_test', PARKING_DEVICE_TOKEN: 'test-token' };
  const api = await listen(t, snapshotHandler(env));

  assert.equal((await post(api, { token: 'wrong' })).status, 401);
  assert.equal((await post(api, { type: 'image/png' })).status, 415);
  assert.equal((await post(api, { body: Buffer.from('not a jpeg') })).status, 400);
  assert.equal((await post(api, { headers: { 'X-Event-Type': 'DOOR_OPENED' } })).status, 400);
  assert.equal((await post(api, { headers: { 'X-Face-Name': '../etc' } })).status, 400);
  assert.equal((await post(api, { headers: { 'X-Event-Type': 'FACE_UNKNOWN' } })).status, 400); // name only for known faces
  assert.equal((await post(api, { headers: { 'X-Occurred-At': 'yesterday' } })).status, 400);
  const big = Buffer.concat([JPEG, Buffer.alloc(1_000_001)]);
  assert.equal((await post(api, { body: big })).status, 413);
  assert.equal((await fetch(api + '/api/snapshot')).status, 405);
  assert.equal(supa.objects.size, 0);
  assert.equal(supa.rows.size, 0);
});

test('storage outage gives 503 so the gateway keeps the photo and retries', async (t) => {
  const supa = await fakeSupabase(t, { failUpload: true });
  const env = { SUPABASE_URL: supa.url, SUPABASE_SECRET_KEY: 'sb_secret_test', PARKING_DEVICE_TOKEN: 'test-token' };
  const api = await listen(t, snapshotHandler(env));
  assert.equal((await post(api)).status, 503);
  assert.equal(supa.rows.size, 0);
});

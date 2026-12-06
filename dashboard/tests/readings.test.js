import assert from 'node:assert/strict';
import { createServer } from 'node:http';
import { test } from 'node:test';
import { bucket, parseReading, readingsHandler } from '../server/readings.js';
import { lightLabel, lightPercent } from '../src/services/light.js';
import { mergeSeries } from '../src/services/series.js';

const row = (over = {}) => ({
  reading_id: 'r1', node_id: 'node-1', node_boot_id: 'gw-abc', seq_no: 1,
  sampled_at: '2026-12-06T08:00:00.000Z', temperature_c: 25.5, humidity_pct: 60, light_raw: 2000, ...over,
});

async function call(t, handler, { method = 'GET', url = '/api/readings', body, headers = {} } = {}) {
  const server = createServer(handler);
  await new Promise((r) => server.listen(0, '127.0.0.1', r));
  t.after(() => server.close());
  const res = await fetch(`http://127.0.0.1:${server.address().port}${url}`, {
    method, headers, body: body && JSON.stringify(body),
  });
  return { status: res.status, body: await res.json(), cache: res.headers.get('cache-control') };
}

function memory() {
  const rows = [];
  return {
    rows,
    async insert(r) {
      if (rows.some((x) => x.reading_id === r.reading_id)) return false;
      rows.push(r);
      return true;
    },
    async since(iso) { return rows.filter((r) => r.sampled_at >= iso); },
  };
}

test('readings validate values and reject junk', () => {
  assert.ok(parseReading(row()));
  assert.equal(parseReading(row({ temperature_c: 500 })), null);
  assert.equal(parseReading(row({ humidity_pct: -1 })), null);
  assert.equal(parseReading(row({ light_raw: 1.5 })), null);
  assert.equal(parseReading(row({ reading_id: 'bad id!' })), null);
  assert.equal(parseReading(row({ sampled_at: 'yesterday' })), null);
  assert.deepEqual(parseReading(row({ temperature_c: null, humidity_pct: null })).temperature_c, null);
});

test('POST needs the device token, stores once and treats a retry as duplicate', async (t) => {
  const store = memory();
  const handler = readingsHandler({ PARKING_DEVICE_TOKEN: 'secret' }, { store });
  const json = { 'content-type': 'application/json' };
  assert.equal((await call(t, handler, { method: 'POST', body: row(), headers: json })).status, 401);
  const auth = { ...json, authorization: 'Bearer secret' };
  assert.equal((await call(t, handler, { method: 'POST', body: row(), headers: auth })).status, 201);
  const again = await call(t, handler, { method: 'POST', body: row(), headers: auth });
  assert.deepEqual([again.status, again.body.duplicate], [200, true]);
  assert.equal((await call(t, handler, { method: 'POST', body: row({ humidity_pct: 200 }), headers: auth })).status, 400);
  assert.equal(store.rows.length, 1);
});

test('GET returns 5-minute averages for the asked hours, capped at 48', async (t) => {
  const store = memory();
  const now = Date.now();
  store.rows.push(row({ reading_id: 'a', sampled_at: new Date(now - 60e3).toISOString(), temperature_c: 24 }));
  store.rows.push(row({ reading_id: 'b', sampled_at: new Date(now - 30e3).toISOString(), temperature_c: 26 }));
  store.rows.push(row({ reading_id: 'c', sampled_at: new Date(now - 30 * 3600e3).toISOString() }));
  const res = await call(t, readingsHandler({}, { store }), { url: '/api/readings?hours=999' });
  assert.equal(res.body.hours, 48);
  assert.ok(res.cache.includes('max-age=60'));
  const day = await call(t, readingsHandler({}, { store }), { url: '/api/readings?hours=24' });
  const temps = day.body.points.map((p) => p.temperature);
  assert.ok(temps.includes(25) || temps.length === 2); // a and b share a bucket unless it splits at :x5
});

test('bucket averages each field and skips missing values', () => {
  const pts = bucket([
    row({ sampled_at: '2026-12-06T08:01:00Z', temperature_c: 20, light_raw: null }),
    row({ sampled_at: '2026-12-06T08:03:00Z', temperature_c: 30, light_raw: 1000 }),
    row({ sampled_at: '2026-12-06T08:07:00Z', temperature_c: 22 }),
  ]);
  assert.equal(pts.length, 2);
  assert.deepEqual([pts[0].temperature, pts[0].light], [25, 1000]);
  assert.equal(pts[0].t, '2026-12-06T08:02:30.000Z');
});

test('light percent follows the wiring direction and has a readable label', () => {
  assert.equal(lightPercent(4095), 100);
  assert.equal(lightPercent(4095, true), 0);
  assert.equal(lightPercent(2048), 50);
  assert.equal(lightPercent(null), null);
  assert.deepEqual([lightLabel(80), lightLabel(40), lightLabel(5), lightLabel(null)], ['สว่าง', 'สลัว', 'มืด', 'ไม่มีข้อมูล']);
});

test('live samples only fill in after the last stored point', () => {
  const history = [{ t: '2026-12-06T08:02:30.000Z', temperature: 25, humidity: 60, light: 2048 }];
  const samples = [
    { timestamp: '2026-12-06T08:01:00.000Z', temperature: 99, humidity: 1, ldrRaw: 0 },
    { timestamp: '2026-12-06T08:10:00.000Z', temperature: 26, humidity: 61, ldrRaw: 4095 },
  ];
  const s = mergeSeries(history, samples, false);
  assert.deepEqual(s.map((p) => p.temperature), [25, 26]);
  assert.deepEqual(s.map((p) => p.light), [50, 100]);
});

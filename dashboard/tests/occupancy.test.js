import assert from 'node:assert/strict';
import { test } from 'node:test';
import { thaiDuration, timeline, validChanges } from '../src/services/occupancy.js';

const H = 3600e3;
const body = (changes, start = 'VACANT') => ({
  since: new Date(0).toISOString(), start_state: start,
  changes: changes.map(([state, t]) => ({ state, occurred_at: new Date(t).toISOString() })),
});

test('timeline splits the window into segments and counts entries and parked time', () => {
  const h = validChanges(body([['OCCUPIED', 2 * H], ['VACANT', 5 * H], ['OCCUPIED', 20 * H]]));
  const t = timeline(h, 24 * H);
  assert.deepEqual(t.segments.map((s) => s.state), ['VACANT', 'OCCUPIED', 'VACANT', 'OCCUPIED']);
  assert.equal(t.entries, 2);
  assert.equal(t.occupiedMs, 3 * H + 4 * H);
});

test('a car parked before the window counts as parked time but not as an entry', () => {
  const t = timeline(validChanges(body([['VACANT', 1 * H]], 'OCCUPIED')), 2 * H);
  assert.equal(t.entries, 0);
  assert.equal(t.occupiedMs, 1 * H);
});

test('invalid history is ignored', () => {
  assert.equal(validChanges({ changes: 'x' }), null);
  assert.equal(validChanges({ since: 'nope', start_state: 'VACANT', changes: [] }), null);
  assert.deepEqual(validChanges(body([['WHAT', 1]])).changes, []);
  assert.deepEqual(timeline(null, 1), { segments: [], entries: 0, occupiedMs: 0 });
});

test('durations read naturally in Thai', () => {
  assert.equal(thaiDuration(30e3), 'ไม่ถึง 1 นาที');
  assert.equal(thaiDuration(45 * 60e3), '45 นาที');
  assert.equal(thaiDuration(75 * 60e3), '1 ชม. 15 นาที');
  assert.equal(thaiDuration(2 * H), '2 ชม.');
});

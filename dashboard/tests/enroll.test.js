import assert from 'node:assert/strict';
import { test } from 'node:test';
import { parsePayload } from '../src/services/protocol.js';

const base = {
  schemaVersion: 2,
  deviceId: 'garage-01',
  timestamp: new Date().toISOString(),
  timeSynced: true,
  simulatedHardware: false,
};

test('telemetry carries the enrolled names, and only names', () => {
  const ok = parsePayload('telemetry', JSON.stringify({ ...base, enrolled: ['patr', 'friend_1'] }), 'garage-01');
  assert.deepEqual(ok.enrolled, ['patr', 'friend_1']);
  assert.equal(parsePayload('telemetry', JSON.stringify(base), 'garage-01').enrolled, null);
  assert.throws(() =>
    parsePayload('telemetry', JSON.stringify({ ...base, enrolled: ['<img src=x>'] }), 'garage-01'),
  );
  assert.throws(() => parsePayload('telemetry', JSON.stringify({ ...base, enrolled: 'patr' }), 'garage-01'));
});

test('events keep their eventId so a later photo update can merge', () => {
  const p = parsePayload(
    'event',
    JSON.stringify({ ...base, type: 'FACE_MATCHED', message: 'patr', eventId: 'e1', commandId: null }),
    'garage-01',
  );
  assert.equal(p.eventId, 'e1');
});

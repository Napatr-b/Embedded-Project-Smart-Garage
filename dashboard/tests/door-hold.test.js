import assert from 'node:assert/strict';
import { test } from 'node:test';
import { CommandTracker, enrollInfo, parsePayload } from '../src/services/protocol.js';

const base = {
  schemaVersion: 2,
  deviceId: 'garage-01',
  timestamp: new Date().toISOString(),
  timeSynced: true,
  simulatedHardware: false,
};
const telemetry = (fields) => parsePayload('telemetry', JSON.stringify({ ...base, ...fields }), 'garage-01');

test('hold countdown fields pass through and are checked', () => {
  const t = telemetry({ door: 'Open', autoCloseInS: 287, holdReason: 'remote', waitingForCar: true });
  assert.equal(t.autoCloseInS, 287);
  assert.equal(t.holdReason, 'remote');
  assert.equal(t.waitingForCar, true);
  assert.throws(() => telemetry({ autoCloseInS: -1 }));
  assert.throws(() => telemetry({ holdReason: 'because' }));
});

test('closed without a hall sensor is shown as closed by angle, not unknown', () => {
  const noSensor = telemetry({ door: 'Closed', doorClosed: null });
  assert.equal(noSensor.door, 'Closed');
  assert.equal(noSensor.closedByAngle, true);
  const notShut = telemetry({ door: 'Closed', doorClosed: false });
  assert.equal(notShut.door, 'Closed'); // the hall sensor only reports "not shut tight"
  assert.equal(notShut.closedByAngle, true);
  assert.equal(notShut.doorClosed, false);
});

test('a close command completes without a hall sensor (no false timeout)', () => {
  const c = new CommandTracker();
  c.start('close', 0, 'c1');
  c.ack({ commandId: 'c1', status: 'accepted' });
  const t = telemetry({ door: 'Closed', doorClosed: null, commandId: 'c1' });
  assert.equal(c.state(t), 'completed');
});

test('enroll info keeps only known keys, short codes and small numbers', () => {
  assert.deepEqual(enrollInfo({ step: 'left', hint: 'turn_more', count: 6, total: 13, evil: 'x' }), {
    step: 'left', hint: 'turn_more', count: 6, total: 13,
  });
  assert.deepEqual(enrollInfo({ step: '<script>', count: 1e9 }), {});
  assert.equal(enrollInfo('nope'), null);
  const e = parsePayload('event', JSON.stringify({
    ...base, type: 'ENROLL_STEP', message: 'x', commandId: 'e1', enroll: { step: 'straight', countdownS: 3 },
  }), 'garage-01');
  assert.deepEqual(e.enroll, { step: 'straight', countdownS: 3 });
});

test('a late recognition names the unknown event it replaces', () => {
  const e = parsePayload('event', JSON.stringify({
    ...base, type: 'FACE_MATCHED', message: 'patr', commandId: null, eventId: 'e2', replacesEventId: 'e1',
  }), 'garage-01');
  assert.equal(e.replacesEventId, 'e1');
});

import assert from 'node:assert/strict';
import { EventEmitter } from 'node:events';
import { test } from 'node:test';
import { clearLogin, loadLogin, saveLogin } from '../src/services/brokerLogin.js';
import { createMqtt, readConfig } from '../src/services/mqtt.js';

function memoryStorage() {
  const m = new Map();
  return { getItem: (k) => m.get(k) ?? null, setItem: (k, v) => m.set(k, v), removeItem: (k) => m.delete(k) };
}

test('login is kept per tab and cleared on sign-out', () => {
  const s = memoryStorage();
  assert.equal(loadLogin(s), null);
  saveLogin({ username: 'garage-web', password: 'pw' }, s);
  assert.deepEqual(loadLogin(s), { username: 'garage-web', password: 'pw' });
  clearLogin(s);
  assert.equal(loadLogin(s), null);
  const broken = { getItem() { throw new Error('blocked'); } };
  assert.equal(loadLogin(broken), null);
});

test('topics default to the contract names the Pi gateway uses', () => {
  const c = readConfig({ VITE_MQTT_URL: 'wss://abc.s1.eu.hivemq.cloud:8884/mqtt', VITE_DEVICE_ID: 'garage-01' });
  assert.equal(c.error, undefined);
  assert.equal(c.topics.command, 'draft/smart-garage/garage-01/command');
  assert.equal(c.topics.telemetry, 'draft/smart-garage/garage-01/telemetry');
});

function fakeConnect(seen) {
  return (url, options) => {
    seen.url = url;
    seen.options = options;
    const client = new EventEmitter();
    client.subscribe = () => {};
    client.end = () => { seen.ended = true; };
    seen.client = client;
    return client;
  };
}

test('the typed login is used for the connection, and a refused login stops retrying', () => {
  const config = readConfig({ VITE_MQTT_URL: 'wss://abc.s1.eu.hivemq.cloud:8884/mqtt', VITE_DEVICE_ID: 'garage-01' });
  const seen = {};
  const events = [];
  createMqtt((e) => events.push(e), config, fakeConnect(seen), { username: 'garage-web', password: 'pw' });
  assert.equal(seen.options.username, 'garage-web');
  assert.equal(seen.options.password, 'pw');
  seen.client.emit('error', Object.assign(new Error('Connection refused: Not authorized'), { code: 5 }));
  assert.equal(seen.ended, true);
  assert.deepEqual(events.at(-1).value, 'auth_failed');
});

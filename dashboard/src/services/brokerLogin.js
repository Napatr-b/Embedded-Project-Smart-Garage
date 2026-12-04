// Broker login for remote commands (PLAN.md D6). Each person types their own MQTT username/password on the
// dashboard; it is never built into the JavaScript bundle (VITE_* values are public). Kept in sessionStorage,
// so it is forgotten when the tab is closed. The broker's credentials/ACL decide who may publish commands.
const KEY = 'smart-garage-broker-login';

export function loadLogin(storage = globalThis.sessionStorage) {
  try {
    const value = JSON.parse(storage?.getItem(KEY) ?? 'null');
    return value && typeof value.username === 'string' && typeof value.password === 'string' &&
      value.username && value.password ? value : null;
  } catch {
    return null; // storage blocked (private mode, sandboxed iframe): ask again
  }
}

export function saveLogin(login, storage = globalThis.sessionStorage) {
  try {
    storage?.setItem(KEY, JSON.stringify(login));
  } catch {
    /* keep it in memory only */
  }
}

export function clearLogin(storage = globalThis.sessionStorage) {
  try {
    storage?.removeItem(KEY);
  } catch {
    /* nothing stored */
  }
}

import { lightPercent } from './light.js';

// Stored 5-minute points (GET /api/readings) + live MQTT samples newer than the last stored point,
// as one time-sorted series with light already in %.
export function mergeSeries(history, samples, darkIsHigh) {
  const stored = history.map((p) => ({
    time: Date.parse(p.t),
    temperature: p.temperature,
    humidity: p.humidity,
    light: lightPercent(p.light, darkIsHigh),
  }));
  const lastStored = stored.length ? stored.at(-1).time : -Infinity;
  const live = samples
    .map((p) => ({
      time: Date.parse(p.timestamp),
      temperature: p.temperature ?? null,
      humidity: p.humidity ?? null,
      light: lightPercent(p.ldrRaw, darkIsHigh),
    }))
    .filter((p) => Number.isFinite(p.time) && p.time > lastStored);
  return [...stored, ...live].filter((p) => Number.isFinite(p.time)).sort((a, b) => a.time - b.time);
}

import { useEffect, useState } from 'react';

// Environment history for the trend chart: GET /api/readings?hours=24 (the Pi stores one averaged reading
// every ~2 minutes in Supabase; the API returns 5-minute averages). Refreshed every 5 minutes; the live
// MQTT samples fill in the minutes since the last stored point.
const REFRESH_MS = 5 * 60 * 1000;

export function validPoint(p) {
  return (
    p && typeof p.t === 'string' && Number.isFinite(Date.parse(p.t)) &&
    ['temperature', 'humidity', 'light'].every((k) => p[k] === null || Number.isFinite(p[k]))
  );
}

function demoHistory() {
  const now = Date.now();
  return Array.from({ length: 288 }, (_, i) => {
    const t = now - (288 - i) * 5 * 60 * 1000;
    const day = Math.sin(((new Date(t).getHours() + new Date(t).getMinutes() / 60 - 9) / 24) * 2 * Math.PI);
    return {
      t: new Date(t).toISOString(),
      temperature: +(28 + day * 3).toFixed(1),
      humidity: +(65 - day * 8).toFixed(1),
      light: Math.round(Math.max(150, 2000 + day * 1800)),
    };
  });
}

export function useHistory({ demo = false, hours = 24 } = {}) {
  const [history, setHistory] = useState({ points: [], failed: false, loading: true });

  useEffect(() => {
    if (demo) {
      setHistory({ points: demoHistory(), failed: false, loading: false });
      return undefined;
    }
    const lifetime = new AbortController();
    async function refresh() {
      try {
        const response = await fetch(`/api/readings?hours=${hours}`, {
          signal: AbortSignal.any([lifetime.signal, AbortSignal.timeout(8000)]),
        });
        if (!response.ok) throw new Error('Readings API unavailable');
        const body = await response.json();
        const points = Array.isArray(body?.points) ? body.points.filter(validPoint) : [];
        if (!lifetime.signal.aborted) setHistory({ points, failed: false, loading: false });
      } catch {
        if (!lifetime.signal.aborted) setHistory((h) => ({ ...h, failed: true, loading: false }));
      }
    }
    refresh();
    const timer = setInterval(refresh, REFRESH_MS);
    return () => {
      lifetime.abort();
      clearInterval(timer);
    };
  }, [demo, hours]);

  return history;
}

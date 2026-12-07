import { useEffect, useState } from 'react';
import { validChanges } from './services/occupancy.js';

// Latest parking state from the backend (Supabase via GET /api/parking).
// Polled every 5 s so the card works even when MQTT is not connected. ?hours=24 adds the bay's changes
// in the last 24 h (data.history) for the occupancy timeline.
const STATES = ['OCCUPIED', 'VACANT', 'UNKNOWN'];

export function validParking(result) {
  if (!STATES.includes(result?.state)) return false;
  if (result.state === 'UNKNOWN') return result.occurred_at === null;
  return (
    typeof result.occurred_at === 'string' &&
    Number.isFinite(Date.parse(result.occurred_at))
  );
}

export function useParking(enabled = true) {
  const [parking, setParking] = useState({ data: null, failed: false });

  useEffect(() => {
    if (!enabled) return undefined;
    const lifetime = new AbortController();
    let loading = false;
    async function refresh() {
      if (loading) return;
      loading = true;
      try {
        const response = await fetch('/api/parking?hours=24', {
          cache: 'no-store',
          signal: AbortSignal.any([lifetime.signal, AbortSignal.timeout(4500)]),
        });
        if (!response.ok) throw new Error('Parking API unavailable');
        const result = await response.json();
        if (!validParking(result))
          throw new Error('Invalid parking API response');
        if (!lifetime.signal.aborted)
          setParking({ data: { ...result, history: validChanges(result) }, failed: false });
      } catch {
        if (!lifetime.signal.aborted)
          setParking((p) => ({ ...p, failed: true }));
      } finally {
        loading = false;
      }
    }
    refresh();
    const timer = setInterval(refresh, 5000);
    return () => {
      clearInterval(timer);
      lifetime.abort();
    };
  }, [enabled]);

  return parking;
}

// Bay occupancy timeline from the parking API (GET /api/parking?hours=24):
// start_state (the state when the window began) + the changes in the window -> segments and stats.
const STATES = ['OCCUPIED', 'VACANT', 'UNKNOWN'];

export function validChanges(body) {
  if (!body || !Array.isArray(body.changes)) return null;
  const since = Date.parse(body.since);
  if (!Number.isFinite(since) || !STATES.includes(body.start_state)) return null;
  const changes = body.changes
    .filter((c) => STATES.includes(c?.state) && Number.isFinite(Date.parse(c?.occurred_at)))
    .map((c) => ({ state: c.state, time: Date.parse(c.occurred_at) }))
    .sort((a, b) => a.time - b.time);
  return { since, startState: body.start_state, changes };
}

// -> { segments: [{from, to, state}], entries, occupiedMs }
export function timeline(history, now) {
  if (!history) return { segments: [], entries: 0, occupiedMs: 0 };
  const { since, startState, changes } = history;
  const segments = [];
  let state = startState;
  let from = since;
  let entries = 0;
  for (const c of changes) {
    if (c.time < since || c.time > now) continue;
    if (c.time > from) segments.push({ from, to: c.time, state });
    if (c.state === 'OCCUPIED' && state !== 'OCCUPIED') entries += 1;
    state = c.state;
    from = c.time;
  }
  if (now > from) segments.push({ from, to: now, state });
  const occupiedMs = segments.filter((s) => s.state === 'OCCUPIED').reduce((t, s) => t + (s.to - s.from), 0);
  return { segments, entries, occupiedMs };
}

// 75 min -> "1 ชม. 15 นาที"
export function thaiDuration(ms) {
  const min = Math.max(0, Math.floor(ms / 60000));
  if (min < 1) return 'ไม่ถึง 1 นาที';
  const h = Math.floor(min / 60), m = min % 60;
  if (!h) return `${m} นาที`;
  return m ? `${h} ชม. ${m} นาที` : `${h} ชม.`;
}

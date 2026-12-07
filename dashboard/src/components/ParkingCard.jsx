import { Badge } from './Common.jsx';
import { thaiDuration, timeline } from '../services/occupancy.js';

// Bay card: is the bay free, for how long, the live ultrasonic distance against the thresholds,
// and a 24 h occupancy timeline (from the parking events stored in Supabase).

const hhmm = (t) => new Date(t).toLocaleTimeString('th-TH', { hour: '2-digit', minute: '2-digit' });

export default function ParkingCard({ data: d, parking, gatewayOnline, now }) {
  const stored = parking.data?.state;
  // Live state from the gateway first (sent every heartbeat), else the last stored change.
  const occupied = d.occupied ?? (stored === 'OCCUPIED' ? true : stored === 'VACANT' ? false : null);
  // How long: the gateway's own confirm time first (live), else the last stored change if it matches.
  const liveSince = Date.parse(d.occupiedSince);
  const lastChange = Date.parse(parking.data?.occurred_at);
  const storedMatches = (stored === 'OCCUPIED') === occupied && stored !== 'UNKNOWN';
  const since = d.occupied != null && Number.isFinite(liveSince) ? Math.max(0, now - liveSince)
    : storedMatches && Number.isFinite(lastChange) ? Math.max(0, now - lastChange) : null;

  const cm = d.distanceCm;
  const occBelow = d.occupiedBelowCm ?? 60;
  const vacAbove = d.vacantAboveCm ?? 80;
  // Scale to the thresholds, so a tabletop model (e.g. 8 / 12 cm) gets a readable gauge too.
  const GAUGE_MAX_CM = Math.max(10, Math.ceil((vacAbove * 1.6) / 5) * 5);
  const pct = (v) => `${Math.min(100, Math.max(0, (v / GAUGE_MAX_CM) * 100))}%`;

  const { segments, entries, occupiedMs } = timeline(parking.data?.history, now);
  const windowStart = parking.data?.history?.since;

  const title = occupied == null ? 'ยังไม่ทราบสถานะ' : occupied ? 'มีรถจอดอยู่' : 'ว่าง พร้อมจอด';
  const sinceText = since == null ? '' : `${occupied ? 'จอดมาแล้ว' : 'ว่างมาแล้ว'} ${thaiDuration(since)}`;
  const sensorText = cm != null
    ? `${cm.toFixed(1)} ซม.`
    : gatewayOnline ? 'ไม่ได้รับเสียงสะท้อน' : 'Gateway ออฟไลน์';

  return (
    <article className="card parking-card">
      <div className="card-heading">
        <div><span className="eyebrow">พื้นที่จอดรถ</span><h2>ช่องจอด</h2></div>
        <Badge tone={occupied == null ? 'neutral' : occupied ? 'warn' : 'good'}>
          {occupied == null ? 'ไม่ทราบ' : occupied ? 'มีรถ' : 'ว่าง'}
        </Badge>
      </div>

      <div className="parking-content">
        <div className={`parking-visual ${occupied ? 'occupied' : ''}`} aria-hidden="true">
          <span>{occupied ? '🚗' : occupied === false ? 'P' : '?'}</span>
        </div>
        <div>
          <strong>{title}</strong>
          {sinceText && <small className="parking-since">{sinceText}</small>}
        </div>
      </div>

      <div className="bay-gauge" role="img"
        aria-label={`ระยะจากเซนเซอร์ ${sensorText}: ใกล้กว่า ${occBelow} ซม. คือมีรถ ไกลกว่า ${vacAbove} ซม. คือว่าง`}>
        <div className="bay-gauge-head"><span>ระยะจากเซนเซอร์</span><strong>{sensorText}</strong></div>
        <div className="bay-track">
          <i className="zone car" style={{ left: 0, width: pct(occBelow) }} />
          <i className="zone unsure" style={{ left: pct(occBelow), width: `calc(${pct(vacAbove)} - ${pct(occBelow)})` }} />
          <i className="zone free" style={{ left: pct(vacAbove), right: 0 }} />
          {cm != null && <b className="bay-marker" style={{ left: pct(cm) }} />}
        </div>
        <div className="bay-scale marks">
          <span style={{ left: 0 }}>0</span>
          <span style={{ left: pct(occBelow) }}>{occBelow}</span>
          <span style={{ left: pct(vacAbove) }}>{vacAbove}</span>
          <span style={{ right: 0 }}>{GAUGE_MAX_CM}+ ซม.</span>
        </div>
        <div className="bay-legend"><span><i className="car" />มีรถ</span><span><i className="unsure" />ไม่แน่ใจ</span><span><i className="free" />ว่าง</span></div>
      </div>

      <div className="bay-timeline">
        <div className="bay-gauge-head">
          <span>24 ชั่วโมงล่าสุด</span>
          <strong>{parking.data?.history ? `รถเข้า ${entries} ครั้ง · จอดรวม ${thaiDuration(occupiedMs)}` : '—'}</strong>
        </div>
        {segments.length ? (
          <>
            <div className="bay-strip" role="img" aria-label={`ช่วงที่มีรถจอดใน 24 ชั่วโมง: ${entries} ครั้ง`}>
              {segments.map((s) => (
                <i key={s.from} className={s.state.toLowerCase()}
                  style={{ left: `${((s.from - windowStart) / (now - windowStart)) * 100}%`,
                    width: `${((s.to - s.from) / (now - windowStart)) * 100}%` }}
                  title={`${hhmm(s.from)}–${hhmm(s.to)} ${s.state === 'OCCUPIED' ? 'มีรถ' : s.state === 'VACANT' ? 'ว่าง' : 'ไม่ทราบ'}`} />
              ))}
            </div>
            <div className="bay-scale"><span>{hhmm(windowStart)}</span><span>ตอนนี้</span></div>
          </>
        ) : (
          <small className="subtle">{parking.failed ? 'โหลดประวัติไม่สำเร็จ' : 'ยังไม่มีข้อมูล'}</small>
        )}
      </div>
    </article>
  );
}

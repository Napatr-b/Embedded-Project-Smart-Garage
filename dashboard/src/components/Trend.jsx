import { useState } from 'react';
import { thaiTime } from './Common.jsx';
import { mergeSeries } from '../services/series.js';

// Environment chart over 1 h / 6 h / 24 h: temperature (left axis, °C), humidity and light (right axis, %).
// Stored history comes from GET /api/readings (5-minute averages from Supabase); live MQTT samples
// (every ~3 s) fill in the time since the last stored point. The x axis is real time, so gaps show as
// breaks in the lines (gateway or node offline).
const RANGES = [
  { hours: 1, label: '1 ชม.' },
  { hours: 6, label: '6 ชม.' },
  { hours: 24, label: '24 ชม.' },
];
const GAP_MS = 15 * 60 * 1000; // no data for 15 minutes = break the line
const X0 = 48, X1 = 688, Y0 = 30, Y1 = 160;

function path(points, key, x, y) {
  let d = '';
  let prev = null;
  for (const p of points) {
    if (p[key] == null) {
      prev = null;
      continue;
    }
    const jump = !prev || p.time - prev.time > GAP_MS;
    d += `${jump ? 'M' : 'L'}${x(p.time).toFixed(1)},${y(p[key]).toFixed(1)} `;
    prev = p;
  }
  return d.trim();
}

const hhmm = (t) => new Date(t).toLocaleTimeString('th-TH', { hour: '2-digit', minute: '2-digit' });

export default function Trend({ history, samples, darkIsHigh, now }) {
  const [hours, setHours] = useState(24);
  const end = now || Date.now();
  const start = end - hours * 3600e3;
  const all = mergeSeries(history.points || [], samples, darkIsHigh);
  const points = all.filter((p) => p.time >= start);

  const temps = points.map((p) => p.temperature).filter((v) => v != null);
  const tMin = Math.floor(Math.min(...temps, 25) - 1);
  const tMax = Math.ceil(Math.max(...temps, 30) + 1);
  const x = (t) => X0 + ((t - start) / (end - start)) * (X1 - X0);
  const yT = (v) => Y1 - ((v - tMin) / (tMax - tMin)) * (Y1 - Y0);
  const yP = (v) => Y1 - (v / 100) * (Y1 - Y0);
  const ticks = [0, 1, 2, 3, 4].map((i) => start + (i * (end - start)) / 4);
  // Table: the stored 5-minute points (live samples are too many to list), newest first.
  const rows = points.filter((p) => p.time <= (history.points?.length ? Date.parse(history.points.at(-1).t) : 0))
    .slice()
    .reverse();

  return (
    <section className="panel trend">
      <div className="section-head">
        <div>
          <span className="eyebrow">ENVIRONMENT TREND</span>
          <h2>สภาพแวดล้อมย้อนหลัง</h2>
        </div>
        <div className="range-tabs" role="group" aria-label="ช่วงเวลาของกราฟ">
          {RANGES.map((r) => (
            <button key={r.hours} type="button" className={hours === r.hours ? 'on' : ''}
              aria-pressed={hours === r.hours} onClick={() => setHours(r.hours)}>
              {r.label}
            </button>
          ))}
        </div>
      </div>
      <div className="legend">
        <span><i className="temp" />อุณหภูมิ °C (แกนซ้าย)</span>
        <span><i className="humid" />ความชื้น % (แกนขวา)</span>
        <span><i className="light" />ความสว่าง % (แกนขวา)</span>
      </div>
      {history.failed && (
        <p className="subtle">โหลดข้อมูลย้อนหลังไม่สำเร็จ แสดงเฉพาะค่าสดตั้งแต่เปิดหน้านี้</p>
      )}
      {points.length ? (
        <>
          <svg viewBox="0 0 740 190" role="img"
            aria-label={`กราฟ ${hours} ชั่วโมงล่าสุด: อุณหภูมิเส้นเขียว ความชื้นเส้นม่วงประ ความสว่างเส้นส้มจุด`}>
            <text x="5" y="20">°C</text>
            <text x="700" y="20">%</text>
            {[0, 1, 2, 3, 4].map((i) => {
              const yy = Y0 + (i * (Y1 - Y0)) / 4;
              return (
                <g key={i}>
                  <line x1={X0} x2={X1} y1={yy} y2={yy} stroke="#e7ede9" />
                  <text x="10" y={yy + 4}>{(tMax - (i * (tMax - tMin)) / 4).toFixed(0)}</text>
                  <text x="700" y={yy + 4}>{100 - i * 25}</text>
                </g>
              );
            })}
            {ticks.map((t, i) => (
              <text key={t} x={x(t)} y="182" textAnchor={i === 0 ? 'start' : i === 4 ? 'end' : 'middle'}>
                {i === 4 ? 'ตอนนี้' : hhmm(t)}
              </text>
            ))}
            <path d={path(points, 'light', x, yP)} className="light-line" />
            <path d={path(points, 'humidity', x, yP)} className="humid-line" />
            <path d={path(points, 'temperature', x, yT)} className="temp-line" />
          </svg>
          <details>
            <summary>ดูค่ากราฟเป็นตาราง (ค่าเฉลี่ยทุก 5 นาที)</summary>
            <div className="table-wrap">
              <table>
                <thead>
                  <tr><th>เวลา</th><th>°C</th><th>%RH</th><th>แสง %</th></tr>
                </thead>
                <tbody>
                  {rows.map((p) => (
                    <tr key={p.time}>
                      <td>{thaiTime(new Date(p.time).toISOString(), true)}</td>
                      <td>{p.temperature?.toFixed(1) ?? '—'}</td>
                      <td>{p.humidity?.toFixed(1) ?? '—'}</td>
                      <td>{p.light ?? '—'}</td>
                    </tr>
                  ))}
                  {!rows.length && <tr><td colSpan="4">ยังไม่มีค่าที่บันทึกในช่วงนี้</td></tr>}
                </tbody>
              </table>
            </div>
          </details>
        </>
      ) : (
        <p className="empty">
          {history.loading ? 'กำลังโหลดข้อมูลย้อนหลัง…' : 'ยังไม่มีข้อมูลในช่วงนี้ (Gateway บันทึกค่าเฉลี่ยทุก 2 นาที)'}
        </p>
      )}
    </section>
  );
}

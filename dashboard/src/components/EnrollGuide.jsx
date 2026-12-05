import { useEffect, useRef, useState } from 'react';
import { thaiText } from '../services/voice.js';

// Full-screen guide for face enrollment, made to be followed while looking at the camera:
// - every step is spoken (and hints like "come a little closer"), so nobody has to read small text;
// - a beep for each countdown second and each photo taken, so the person knows it is working;
// - huge arrow / countdown / progress, readable from a metre away out of the corner of the eye.
// Put this screen next to the camera with the sound on. Steps and counts come from the gateway
// (face.guide, see gateway-pi/enrollment.py); the countdown runs locally from when the step arrived.

const ICONS = { ready: '◎', straight: '◉', left: '←', right: '→' };
const HINT_REPEAT_MS = 4000;

export default function EnrollGuide({ face, voice, onCancel, onClose }) {
  const g = face.guide || {};
  const finished = face.status === 'completed' || face.status === 'rejected';
  const ok = face.status === 'completed';
  const [now, setNow] = useState(Date.now());
  const [sound, setSound] = useState(voice.enabled);
  const spoken = useRef({ stepAt: 0, photoAt: 0, hint: null, hintAt: 0, tick: null, result: null });

  // Countdown: fast timer only while counting, so the number and the ticks stay in step.
  const countdownEnd = g.type === 'ENROLL_STEP' && g.countdownS ? g.at + g.countdownS * 1000 : 0;
  const counting = !finished && countdownEnd > now;
  useEffect(() => {
    const t = setInterval(() => setNow(Date.now()), 100);
    return () => clearInterval(t);
  }, []);

  const left = counting ? Math.ceil((countdownEnd - now) / 1000) : 0;

  // New step: say it (interrupting any hint), then tick down; "go" beep when photos start.
  useEffect(() => {
    const m = spoken.current;
    if (g.type === 'ENROLL_STEP' && g.at !== m.stepAt) {
      m.stepAt = g.at;
      m.hint = null;
      voice.say(g.step, { interrupt: true });
    }
    if (g.type === 'ENROLL_PROGRESS' && g.at !== m.photoAt) {
      m.photoAt = g.at;
      voice.beep('snap');
      voice.vibrate(30);
    }
  }, [g.type, g.at, g.step, voice]);

  useEffect(() => {
    const m = spoken.current;
    if (!countdownEnd) return;
    const key = `${countdownEnd}:${left}`;
    if (m.tick === key) return;
    m.tick = key;
    if (left > 0 && left <= 3) voice.beep('tick');
    if (left === 0 && now >= countdownEnd && now - countdownEnd < 400) voice.beep('go');
  }, [countdownEnd, left, now, voice]);

  // Hints: spoken when they change (or every few seconds if still the same), never over a step prompt.
  useEffect(() => {
    const m = spoken.current;
    if (g.type !== 'ENROLL_HINT' || !g.hint || counting || voice.speaking()) return;
    const t = Date.now();
    if (g.hint !== m.hint || t - m.hintAt >= HINT_REPEAT_MS) {
      m.hint = g.hint;
      m.hintAt = t;
      voice.say(g.hint);
    }
  }, [g.type, g.hint, g.at, counting, voice]);

  // Result.
  useEffect(() => {
    const m = spoken.current;
    if (!finished || m.result === face.status) return;
    m.result = face.status;
    if (ok) voice.beep('done');
    voice.say(ok ? 'done' : 'failed', { interrupt: true });
  }, [finished, ok, face.status, voice]);

  useEffect(() => () => voice.stop(), [voice]);

  const step = finished ? (ok ? 'done' : 'failed') : g.step || 'ready';
  const title = g.type === 'SENT' ? 'กำลังเริ่ม…' : thaiText(step) || face.message;
  const hint = !finished && !counting && g.type === 'ENROLL_HINT' && g.hint ? thaiText(g.hint) : '';
  const total = g.total || 13;
  const count = finished && ok ? total : g.count || 0;
  const toggleSound = () => {
    voice.setEnabled(!sound);
    setSound(!sound);
  };

  return (
    <div className={`enroll-guide ${finished ? (ok ? 'ok' : 'bad') : ''}`} role="dialog" aria-modal="true"
         aria-label={`ลงทะเบียนใบหน้า ${face.name}`}>
      <div className="guide-top">
        <span>ลงทะเบียน <strong>{face.name}</strong>{g.index ? ` · ขั้นที่ ${g.index}/${g.of || 3}` : ''}</span>
        <button type="button" className="guide-sound" onClick={toggleSound} aria-pressed={sound}>
          {sound ? '🔊 เสียงเปิด' : '🔇 เสียงปิด'}
        </button>
      </div>

      <div className="guide-main" aria-live="assertive">
        <div className={`guide-icon step-${step}`} aria-hidden="true">
          {counting ? <span className="guide-count">{left}</span> : finished ? (ok ? '✓' : '!') : ICONS[step] || '◎'}
        </div>
        <h2 className="guide-title">{title}</h2>
        {counting && <p className="guide-sub">เตรียมตัว… เริ่มถ่ายใน {left}</p>}
        {hint && <p className="guide-hint">{hint}</p>}
        {finished && <p className="guide-sub">{face.message}</p>}
      </div>

      {!finished && g.stepTotal ? (
        <div className="guide-dots" aria-label={`ถ่ายแล้ว ${g.stepCount || 0} จาก ${g.stepTotal} รูปในขั้นนี้`}>
          {Array.from({ length: g.stepTotal }, (_, i) => <i key={i} className={i < (g.stepCount || 0) ? 'on' : ''} />)}
        </div>
      ) : null}
      <div className="guide-bar" role="progressbar" aria-valuemin={0} aria-valuemax={total} aria-valuenow={count}>
        <span style={{ width: `${(100 * count) / total}%` }} />
      </div>
      <p className="guide-tip">
        {finished ? '' : 'วางจอนี้ไว้ข้างกล้องและเปิดเสียง ทำตามเสียงบอกได้เลย ไม่ต้องอ่านจอ'}
      </p>

      <div className="guide-actions">
        {finished
          ? <button type="button" className="primary" onClick={onClose}>ปิด</button>
          : <button type="button" className="secondary" onClick={onCancel}>ยกเลิก</button>}
      </div>
    </div>
  );
}

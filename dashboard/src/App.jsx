import { useState } from 'react';
import { useGarage } from './useGarage.js';
import { useParking } from './useParking.js';
import { useHistory } from './useHistory.js';
import { lightLabel, lightPercent } from './services/light.js';
import { canCommand, fresh } from './services/protocol.js';
import { clearLogin, loadLogin, saveLogin } from './services/brokerLogin.js';
import { Badge, Metric, thaiTime, value } from './components/Common.jsx';
import Trend from './components/Trend.jsx';
import EventLog from './components/EventLog.jsx';
import FaceEnroll from './components/FaceEnroll.jsx';
import DoorControl from './components/DoorControl.jsx';

const brokerLabels = { connected: 'เชื่อมต่อแล้ว', connecting: 'กำลังเชื่อมต่อ', reconnecting: 'กำลังเชื่อมต่อใหม่', disconnected: 'ออฟไลน์', unconfigured: 'ยังไม่ตั้งค่า', error: 'เชื่อมต่อผิดพลาด', login_required: 'ต้องเข้าสู่ระบบ', auth_failed: 'รหัสผ่านไม่ถูกต้อง' };
const FACE_EVENTS = ['FACE_MATCHED', 'FACE_RECOGNIZED', 'FACE_UNKNOWN'];
const isDemo = new URLSearchParams(window.location.search).get('mode') === 'demo';

function BrokerLogin({ failed, onLogin }) {
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  return <form className="broker-login" onSubmit={(event) => { event.preventDefault(); if (username && password) onLogin({ username, password }); }}>
    <div><strong>เข้าสู่ระบบเพื่อดูข้อมูลสด</strong><span>ใช้บัญชี MQTT ของคุณ</span></div>
    {failed && <em>ชื่อผู้ใช้หรือรหัสผ่านไม่ถูกต้อง</em>}
    <input aria-label="ชื่อผู้ใช้" placeholder="ชื่อผู้ใช้" autoComplete="username" value={username} onChange={(event) => setUsername(event.target.value)} />
    <input aria-label="รหัสผ่าน" placeholder="รหัสผ่าน" type="password" autoComplete="current-password" value={password} onChange={(event) => setPassword(event.target.value)} />
    <button type="submit" disabled={!username || !password}>เข้าสู่ระบบ</button>
  </form>;
}

export default function App() {
  const [reset, setReset] = useState(0);
  const [offline, setOffline] = useState(false);
  const [paused, setPaused] = useState(false);
  const [login, setLogin] = useState(() => (isDemo ? null : loadLogin()));
  const { state: s, now, command, faceCommand, simulate } = useGarage(isDemo ? 'demo' : 'mqtt', reset, login);
  const signIn = (credentials) => { saveLogin(credentials); setLogin(credentials); };
  const signOut = () => { clearLogin(); setLogin(null); };
  const parking = useParking(!isDemo);
  const history = useHistory({ demo: isDemo });
  const d = s.data;
  const light = lightPercent(d.ldrRaw, !!d.ldrDarkIsHigh);
  const door = d.door || 'Unknown';
  const ready = canCommand(s, now);
  const stale = !fresh(s.telemetryAt, now);
  const gateway = s.online && fresh(s.statusAt, now);
  const stored = parking.data?.state;
  const occupied = stored === 'OCCUPIED' ? true : stored === 'VACANT' ? false : (d.occupied ?? null);
  const faceEvents = s.events.filter((e) => FACE_EVENTS.includes(e.type));
  const lastFace = faceEvents[0];
  const recognized = ['FACE_MATCHED', 'FACE_RECOGNIZED'].includes(lastFace?.type);
  const doorEvents = s.events.filter((e) => e.type?.startsWith('DOOR_'));
  const healthy = gateway && !parking.failed;

  function resetDemo() { setOffline(false); setPaused(false); setReset((n) => n + 1); }

  return <div className="app-shell">
    <header className="topbar">
      <a className="brand" href="#main"><span className="brand-mark">SG</span><span>Smart Garage<small>HOME CONTROL</small></span></a>
      <div className="topbar-right"><span className={`system-state ${gateway ? 'online' : ''}`}><i />{gateway ? 'ระบบออนไลน์' : 'กำลังตรวจสอบระบบ'}</span><span className="clock">{thaiTime(now, true)}</span></div>
    </header>
    <main id="main">
      <div className="page-heading"><div><span className="eyebrow">ภาพรวมวันนี้</span><h1>โรงจอดรถของคุณ</h1><p>ดูสถานะ ควบคุมประตู และตรวจสอบผู้มาเยือนในที่เดียว</p></div><div className="heading-meta"><span className="meta-dot" />อัปเดตล่าสุด {thaiTime(s.receivedAt, true)}</div></div>
      {isDemo && <div className="mode-banner demo"><strong>โหมดทดลอง</strong><span>ข้อมูลจำลอง ไม่ได้เชื่อมต่ออุปกรณ์จริง</span><button className="text-button" onClick={resetDemo}>รีเซ็ต</button></div>}
      {!isDemo && import.meta.env.VITE_LOCAL_TEST === 'true' && <p className="alert">LOCAL TEST · MQTT ไม่เข้ารหัส</p>}
      {!isDemo && ['login_required', 'auth_failed'].includes(s.broker) && <BrokerLogin failed={s.broker === 'auth_failed'} onLogin={signIn} />}
      <section className="status-row" aria-label="สถานะระบบ"><div className="status-item"><span>Broker</span><strong>{brokerLabels[s.broker] || s.broker}</strong><i className={s.broker === 'connected' ? 'ok' : 'warn'} /></div><div className="status-item"><span>Gateway {d.deviceId || ''}</span><strong>{gateway ? 'ออนไลน์' : s.statusAt ? 'ออฟไลน์' : 'ไม่ทราบ'}</strong><i className={gateway ? 'ok' : 'warn'} /></div><div className="status-item"><span>ข้อมูลเซนเซอร์</span><strong>{stale ? 'ข้อมูลเก่า' : 'เป็นปัจจุบัน'}</strong><i className={stale ? 'warn' : 'ok'} /></div></section>
      {!ready && <p className="alert" role="status">ยังส่งคำสั่งไม่ได้ · รอการเชื่อมต่อ Gateway</p>}
      <section className="insight-row" aria-label="สรุปกิจกรรม"><article><span className="insight-icon purple">◉</span><div><small>ผู้มาเยือน</small><strong>{faceEvents.length}<em> ครั้ง</em></strong></div></article><article><span className="insight-icon coral">↕</span><div><small>การเปลี่ยนแปลงประตู</small><strong>{doorEvents.length}<em> ครั้ง</em></strong></div></article><article><span className="insight-icon mint">✓</span><div><small>สุขภาพระบบ</small><strong>{healthy ? 'ปกติ' : 'ตรวจสอบ'} </strong></div></article></section>
      <section className="hero-grid">
        <DoorControl data={d} door={door} ready={ready} pending={s.pending} message={s.message}
          receivedAt={s.receivedAt} now={now} command={command} />
        <div className="side-grid">
          <article className="card visitor-card"><div className="card-heading"><div><span className="eyebrow">กล้องหน้าประตู</span><h2>ผู้มาเยือน</h2></div>{lastFace && <Badge tone={recognized ? 'good' : 'danger'}>{recognized ? 'รู้จัก' : 'ไม่รู้จัก'}</Badge>}</div>{lastFace ? <div className="visitor-content">{lastFace.imageUrl ? <a className="visitor-photo" href={lastFace.imageUrl} target="_blank" rel="noreferrer"><img src={lastFace.imageUrl} alt="ภาพผู้มาเยือนจากกล้องหน้าประตู" /></a> : <span className="visitor-photo"><span>กำลัง<br />อัปโหลดภาพ</span></span>}<div className="visitor-info"><strong>{recognized ? `ผู้ใช้ที่ลงทะเบียน: ${lastFace.message}` : 'ผู้มาเยือนไม่รู้จัก'}</strong><small>{thaiTime(lastFace.timestamp)}</small></div></div> : <div className="visitor-empty"><span>◌</span><p>ยังไม่มีผู้มาเยือน</p><small>ภาพจากกล้องจะแสดงที่นี่</small></div>}</article>
          <article className="card parking-card"><div className="card-heading"><div><span className="eyebrow">พื้นที่จอดรถ</span><h2>ช่องจอด</h2></div><Badge tone={occupied == null ? 'neutral' : occupied ? 'warn' : 'good'}>{occupied == null ? 'ไม่ทราบ' : occupied ? 'มีรถ' : 'ว่าง'}</Badge></div><div className="parking-content"><div className={`parking-visual ${occupied ? 'occupied' : ''}`}><span>{occupied ? '●' : '—'}</span></div><div><strong>{occupied ? 'มีรถจอดอยู่' : occupied === false ? 'พร้อมใช้งาน' : 'รอข้อมูล'}</strong><p>{value(d.distanceCm, 1)} {d.distanceCm == null ? '' : 'ซม.'}</p><small>ระยะจากเซนเซอร์</small></div></div></article>
        </div>
      </section>
      <section className="support-grid"><article className="card history-card"><div className="card-heading"><div><span className="eyebrow">ประวัติกล้อง</span><h2>ผู้มาเยือนล่าสุด</h2></div><span className="subtle">{faceEvents.length} รายการ</span></div><div className="history-list">{faceEvents.slice(0, 4).map((event) => <a className="history-item" href={event.imageUrl || undefined} target="_blank" rel="noreferrer" key={event.id || event.timestamp}><span className="history-thumb">{event.imageUrl ? <img src={event.imageUrl} alt="ภาพผู้มาเยือน" /> : '—'}</span><span><strong>{['FACE_MATCHED', 'FACE_RECOGNIZED'].includes(event.type) ? event.message : 'ผู้มาเยือนไม่รู้จัก'}</strong><small>{thaiTime(event.timestamp, true)}</small></span><i>›</i></a>)}{!faceEvents.length && <p className="empty">ยังไม่มีประวัติจากกล้อง</p>}</div></article><article className="card health-card"><div className="card-heading"><div><span className="eyebrow">สถานะอุปกรณ์</span><h2>Device health</h2></div><span className={`health-pill ${healthy ? 'healthy' : ''}`}><i />{healthy ? 'Healthy' : 'Check'}</span></div><div className="health-list"><div><span>MQTT Broker</span><strong>{brokerLabels[s.broker] || s.broker}</strong></div><div><span>Gateway</span><strong>{gateway ? 'Online' : 'Offline'}</strong></div><div><span>Supabase / Parking API</span><strong>{parking.failed ? 'ไม่ตอบสนอง' : isDemo ? 'Demo mode' : 'พร้อมใช้งาน'}</strong></div></div></article></section>
      {!isDemo && <section className="enroll-grid"><FaceEnroll ready={ready} enrolled={d.enrolled} face={s.face} onCommand={faceCommand} /></section>}
      <section className="metrics" aria-label="ค่าเซนเซอร์"><Metric label="อุณหภูมิ" number={value(d.temperature, 1)} unit="°C" note="DHT" icon="°" /><Metric label="ความชื้น" number={value(d.humidity, 1)} unit="%" note="DHT" icon="≈" /><Metric label="ความสว่าง" number={light == null ? '—' : light} unit={light == null ? '' : '%'} note={`${lightLabel(light)}${d.ldrRaw == null ? '' : ` · LDR ${d.ldrRaw}`}`} icon="☼" /><Metric label="ไฟในโรงรถ" number={d.ledOn == null ? '—' : d.ledOn ? 'เปิด' : 'ปิด'} unit="" note="เปิดเองเมื่อมืด" icon="✦" /></section>
      <Trend history={history} samples={s.samples} darkIsHigh={!!d.ldrDarkIsHigh} now={now} />
      {isDemo && <section className="demo-tools"><div><span className="eyebrow">ทดลองระบบ</span><h2>จำลองสถานการณ์</h2></div><div className="tool-buttons"><button aria-pressed={offline} onClick={() => { simulate('offline'); setOffline(!offline); }}>{offline ? 'เชื่อมต่อ Gateway' : 'Gateway offline'}</button><button aria-pressed={paused} onClick={() => { simulate('stale'); setPaused(!paused); }}>{paused ? 'ส่งข้อมูลต่อ' : 'พักข้อมูล'}</button><button onClick={() => simulate('fault')}>{door === 'Fault' ? 'รีเซ็ต Fault' : 'จำลอง Fault'}</button><button onClick={() => simulate('access')}>จำลองรถเข้า / ออก</button></div></section>}
      <EventLog events={s.events} source={s.source} />
      <footer className="page-footer"><span>Smart Garage · Embedded System 2026</span><span>Face Recognition บน Raspberry Pi Gateway</span></footer>
    </main>
  </div>;
}

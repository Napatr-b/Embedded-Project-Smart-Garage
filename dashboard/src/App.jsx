import { useState } from 'react';
import { useGarage } from './useGarage.js';
import { useParking } from './useParking.js';
import { canCommand, fresh } from './services/protocol.js';
import { clearLogin, loadLogin, saveLogin } from './services/brokerLogin.js';
import { Badge, Metric, thaiTime, value } from './components/Common.jsx';
import Trend from './components/Trend.jsx';
import EventLog from './components/EventLog.jsx';

const doors = {
  Closed: 'ปิดแล้ว',
  Opening: 'กำลังเปิด',
  Open: 'เปิดแล้ว',
  Closing: 'กำลังปิด',
  Stopped: 'หยุดกลางทาง',
  Fault: 'ขัดข้อง',
  Unknown: 'ยังไม่ทราบสถานะ',
};
const brokerLabels = {
  connected: 'เชื่อมต่อแล้ว',
  connecting: 'กำลังเชื่อมต่อ',
  reconnecting: 'กำลังเชื่อมต่อใหม่',
  disconnected: 'ไม่ได้เชื่อมต่อ',
  unconfigured: 'ยังไม่ตั้งค่า',
  error: 'เชื่อมต่อผิดพลาด',
  login_required: 'ต้องเข้าสู่ระบบ',
  auth_failed: 'รหัสผ่านไม่ถูกต้อง',
};

// Broker login (PLAN.md D6): typed per user, kept only for this browser tab.
function BrokerLogin({ failed, onLogin }) {
  const [username, setUsername] = useState(''),
    [password, setPassword] = useState('');
  return (
    <form
      className="broker-login"
      onSubmit={(e) => {
        e.preventDefault();
        if (username && password) onLogin({ username, password });
      }}
    >
      <strong>เข้าสู่ระบบ MQTT Broker เพื่อดูข้อมูลสดและสั่งประตู</strong>
      {failed && <span className="login-error">ชื่อผู้ใช้หรือรหัสผ่านไม่ถูกต้อง</span>}
      <input
        aria-label="ชื่อผู้ใช้"
        placeholder="ชื่อผู้ใช้"
        autoComplete="username"
        value={username}
        onChange={(e) => setUsername(e.target.value)}
      />
      <input
        aria-label="รหัสผ่าน"
        placeholder="รหัสผ่าน"
        type="password"
        autoComplete="current-password"
        value={password}
        onChange={(e) => setPassword(e.target.value)}
      />
      <button type="submit" disabled={!username || !password}>
        เข้าสู่ระบบ
      </button>
    </form>
  );
}
const FACE_EVENTS = ['FACE_MATCHED', 'FACE_UNKNOWN'];
// Open angle of the drawn flap. The real door swings outward from a servo at the top.
const FLAP_OPEN_DEG = 70;

// Live MQTT data by default. The simulator runs only with ?mode=demo.
const isDemo =
  new URLSearchParams(window.location.search).get('mode') === 'demo';

export default function App() {
  const [reset, setReset] = useState(0),
    [offline, setOffline] = useState(false),
    [paused, setPaused] = useState(false),
    [login, setLogin] = useState(() => (isDemo ? null : loadLogin()));
  const {
    state: s,
    now,
    command,
    simulate,
  } = useGarage(isDemo ? 'demo' : 'mqtt', reset, login);
  const signIn = (value) => {
    saveLogin(value);
    setLogin(value);
  };
  const signOut = () => {
    clearLogin();
    setLogin(null);
  };
  const parking = useParking(!isDemo);
  const d = s.data,
    door = d.door || 'Unknown',
    ready = canCommand(s, now),
    stale = !fresh(s.telemetryAt, now),
    gateway = s.online && fresh(s.statusAt, now);

  // Parking: the backend's latest stored event wins; fall back to live MQTT.
  const stored = parking.data?.state;
  const occupied =
    stored === 'OCCUPIED'
      ? true
      : stored === 'VACANT'
        ? false
        : (d.occupied ?? null);
  const lastFace = s.events.find((e) => FACE_EVENTS.includes(e.type));

  function resetDemo() {
    setOffline(false);
    setPaused(false);
    setReset((n) => n + 1);
  }

  return (
    <div className="app-shell">
      <aside className="sidebar">
        <a className="brand" href="#main">
          <span className="brand-icon" aria-hidden="true">
            ⌂
          </span>
          <span>
            Smart Garage<small>EMBEDDED SYSTEM</small>
          </span>
        </a>
        <div className="nav-label">พื้นที่ทำงาน</div>
        <a className="nav-item active" href="#main">
          <span aria-hidden="true">▦</span> ภาพรวมโรงจอดรถ
        </a>
        <a className="nav-item" href="#events">
          <span aria-hidden="true">≡</span> ประวัติเหตุการณ์
        </a>
        <div className="side-project">
          <span className="eyebrow">PROJECT 2026</span>
          <small>
            Sensor Node (ESP32)
            <br />→ Raspberry Pi Gateway
            <br />→ MQTT / Supabase → Web
          </small>
        </div>
        <div className="side-footer">
          <span className="dot" />
          กลุ่ม นอนน้อยนอนไม่พอ
        </div>
      </aside>
      <div className="workspace">
        <header className="topbar">
          <span>
            โรงจอดรถอัจฉริยะ <span className="divider">/</span>{' '}
            <strong>แดชบอร์ด</strong>
          </span>
          <span className="clock">{thaiTime(now)}</span>
        </header>
        <main id="main">
          <div className="page-heading">
            <div>
              <div className="eyebrow">GARAGE OVERVIEW</div>
              <h1>
                Dashboard<span className="heading-dot">.</span>
              </h1>
              <p>สถานะโรงจอดรถ ประตู และสภาพแวดล้อมแบบเรียลไทม์</p>
            </div>
          </div>
          {isDemo && (
            <div className="mode-banner demo">
              <strong>◈ Demo Mode • ข้อมูลจำลอง ไม่ได้เชื่อมต่ออุปกรณ์จริง</strong>
              <button className="text-button" onClick={resetDemo}>
                ↻ รีเซ็ตเดโม
              </button>
            </div>
          )}
          {!isDemo && import.meta.env.VITE_LOCAL_TEST === 'true' && (
            <p className="alert">
              LOCAL TEST • MQTT ไม่เข้ารหัส ใช้เฉพาะเครือข่ายทดสอบ
            </p>
          )}
          {!isDemo && ['login_required', 'auth_failed'].includes(s.broker) && (
            <BrokerLogin failed={s.broker === 'auth_failed'} onLogin={signIn} />
          )}
          <section className="connection-strip" aria-label="สถานะการเชื่อมต่อ">
            <div>
              <small>MQTT BROKER</small>
              <Badge tone={s.broker === 'connected' ? 'good' : 'warn'}>
                {brokerLabels[s.broker] || s.broker}
              </Badge>
              {login && (
                <button className="text-button" onClick={signOut}>
                  ออกจากระบบ
                </button>
              )}
            </div>
            <div>
              <small>GATEWAY {d.deviceId || ''}</small>
              <Badge tone={gateway ? 'good' : 'warn'}>
                {gateway ? 'ออนไลน์' : s.statusAt ? 'ออฟไลน์' : 'ยังไม่ทราบ'}
              </Badge>
            </div>
            <div className="last-seen">
              <small>ข้อมูลล่าสุด</small>
              <span>
                {thaiTime(s.receivedAt, true)}{' '}
                <Badge tone={stale ? 'warn' : 'good'}>
                  {stale ? 'ข้อมูลเก่า' : 'ล่าสุด'}
                </Badge>
              </span>
            </div>
          </section>
          {!ready && (
            <p className="alert" role="status">
              ยังส่งคำสั่งไม่ได้: ต้องเชื่อม Broker และได้รับข้อมูลจาก Gateway ภายใน 15 วินาที
            </p>
          )}
          <div className="primary-grid">
            <section className="panel door-panel">
              <div className="section-head">
                <div>
                  <span className="eyebrow">DOOR CONTROL</span>
                  <h2>ควบคุมประตู</h2>
                </div>
                <Badge
                  tone={
                    door === 'Fault'
                      ? 'danger'
                      : door === 'Unknown'
                        ? 'neutral'
                        : 'good'
                  }
                >
                  {doors[door]}
                </Badge>
              </div>
              <div className="garage-scene" aria-hidden="true">
                <div className="garage-roof" />
                <div className="garage-frame">
                  <div className="garage-dark">
                    <span>SMART GARAGE</span>
                  </div>
                  <div
                    className="garage-flap"
                    style={{
                      transform: `rotateX(${((s.doorPosition ?? 0) / 100) * FLAP_OPEN_DEG}deg)`,
                    }}
                  />
                </div>
                <div className="garage-ground" />
              </div>
              <div className="door-caption">
                <strong>{doors[door]}</strong>
                <span>
                  Hall sensor:{' '}
                  {d.doorClosed == null
                    ? 'ไม่มีข้อมูล'
                    : d.doorClosed
                      ? 'ประตูปิดสนิท'
                      : 'ประตูไม่ได้ปิด'}
                </span>
              </div>
              <div className="controls">
                <button
                  className="primary"
                  disabled={
                    !ready || ['Fault', 'Unknown', 'Open'].includes(door)
                  }
                  onClick={() => command('open')}
                >
                  ↑ เปิดประตู
                </button>
                <button
                  className="secondary"
                  disabled={
                    !ready || ['Fault', 'Unknown', 'Closed'].includes(door)
                  }
                  onClick={() => command('close')}
                >
                  ↓ ปิดประตู
                </button>
                <button
                  className="stop"
                  disabled={!ready}
                  onClick={() => command('stop')}
                >
                  ■ หยุด
                </button>
              </div>
              <div className="command-message" role="status" aria-live="polite">
                {s.pending
                  ? `กำลังรอยืนยัน ${s.pending.action}${s.pending.accepted ? ' • Gateway รับคำสั่งแล้ว' : ''}`
                  : s.message || 'พร้อมรับคำสั่ง'}
              </div>
            </section>
            <div className="right-column">
              <section className="panel parking-panel">
                <div className="section-head">
                  <div>
                    <span className="eyebrow">PARKING SPACE</span>
                    <h2>พื้นที่จอดรถ</h2>
                  </div>
                  <Badge
                    tone={
                      occupied == null ? 'neutral' : occupied ? 'warn' : 'good'
                    }
                  >
                    {occupied == null ? 'ไม่มีข้อมูล' : occupied ? 'มีรถจอด' : 'ว่าง'}
                  </Badge>
                </div>
                <div className="parking-body">
                  <div
                    className={`parking-space ${occupied ? 'occupied' : ''}`}
                    aria-hidden="true"
                  >
                    {occupied ? '▰' : 'P'}
                  </div>
                  <div>
                    <div className="distance">
                      {value(d.distanceCm, 1)}{' '}
                      <small>{d.distanceCm == null ? '' : 'ซม.'}</small>
                    </div>
                    <p>ระยะจาก Ultrasonic</p>
                    {parking.data?.occurred_at && (
                      <small>
                        บันทึกล่าสุด {thaiTime(parking.data.occurred_at)}
                      </small>
                    )}
                    {!isDemo && parking.failed && (
                      <small>โหลดประวัติจอดรถไม่สำเร็จ</small>
                    )}
                  </div>
                </div>
              </section>
              <section className="panel entrance-panel">
                <div className="section-head">
                  <div>
                    <span className="eyebrow">ENTRANCE · FACE RECOGNITION</span>
                    <h2>ผู้มาที่ประตู</h2>
                  </div>
                  {lastFace && (
                    <Badge
                      tone={
                        lastFace.type === 'FACE_MATCHED' ? 'good' : 'danger'
                      }
                    >
                      {lastFace.type === 'FACE_MATCHED'
                        ? 'ผู้ใช้ที่ลงทะเบียน'
                        : 'ไม่รู้จัก'}
                    </Badge>
                  )}
                </div>
                {lastFace ? (
                  <div className="entrance-body">
                    {lastFace.imageUrl && (
                      <a
                        href={lastFace.imageUrl}
                        target="_blank"
                        rel="noreferrer"
                      >
                        <img src={lastFace.imageUrl} alt="ภาพผู้มาที่ประตู" />
                      </a>
                    )}
                    <div>
                      <p>{lastFace.message}</p>
                      <small>{thaiTime(lastFace.timestamp)}</small>
                    </div>
                  </div>
                ) : (
                  <p className="subtle">ยังไม่มีผู้มาที่ประตูในรอบนี้</p>
                )}
              </section>
            </div>
          </div>
          <section className="metrics" aria-label="ค่าเซนเซอร์">
            <Metric
              label="อุณหภูมิ"
              number={value(d.temperature, 1)}
              unit="°C"
              note="DHT"
              icon="♨"
            />
            <Metric
              label="ความชื้น"
              number={value(d.humidity, 1)}
              unit="%RH"
              note="DHT"
              icon="◉"
            />
            <Metric
              label="ระดับแสง"
              number={value(d.ldrRaw)}
              unit="raw"
              note="LDR"
              icon="☼"
            />
            <Metric
              label="ไฟส่องสว่าง"
              number={d.ledOn == null ? 'ไม่มีข้อมูล' : d.ledOn ? 'เปิด' : 'ปิด'}
              unit=""
              note="LED เปิดเมื่อมืด"
              icon="✧"
            />
            <Metric
              label="คุณภาพอากาศ"
              number={value(d.aqi)}
              unit="AQI"
              note={`ENS160 • eCO2 ${value(d.eco2Ppm)} ppm`}
              icon="≋"
            />
          </section>
          <Trend samples={s.samples} />
          {isDemo && (
            <section className="demo-tools">
              <div>
                <span className="eyebrow">DEMO LAB</span>
                <h2>ทดลองสถานการณ์</h2>
              </div>
              <div className="tool-buttons">
                <button
                  aria-pressed={offline}
                  onClick={() => {
                    simulate('offline');
                    setOffline(!offline);
                  }}
                >
                  {offline ? 'เชื่อม Gateway กลับ' : 'จำลอง Gateway offline'}
                </button>
                <button
                  aria-pressed={paused}
                  onClick={() => {
                    simulate('stale');
                    setPaused(!paused);
                  }}
                >
                  {paused ? 'ส่งข้อมูลต่อ' : 'พักข้อมูล (ทดสอบข้อมูลเก่า)'}
                </button>
                <button onClick={() => simulate('fault')}>
                  {door === 'Fault' ? 'รีเซ็ต Fault' : 'จำลอง Fault'}
                </button>
                <button onClick={() => simulate('access')}>
                  จำลองรถเข้า / ออก
                </button>
              </div>
            </section>
          )}
          <EventLog events={s.events} source={s.source} />
          <footer className="page-footer">
            <span>
              Smart Garage <b>·</b> Embedded System 2026
            </span>
            <span>Face Recognition บน Raspberry Pi Gateway</span>
          </footer>
        </main>
      </div>
    </div>
  );
}

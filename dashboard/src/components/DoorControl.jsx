import { Badge } from './Common.jsx';
import { ACTION_LABELS } from '../useGarage.js';

const DOORS = { Closed: 'ปิดอยู่', Opening: 'กำลังเปิด', Open: 'เปิดอยู่', Closing: 'กำลังปิด', Stopped: 'หยุดกลางทาง', Fault: 'ขัดข้อง', Unknown: 'ไม่ทราบสถานะ' };
const REASONS = { remote: 'เปิดค้างจากเว็บ', face: 'เปิดให้ผู้ใช้ที่ลงทะเบียน', car: 'รถจอด/ออกแล้ว กำลังจะปิด' };

const mmss = (s) => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, '0')}`;

// Door card: one toggle (Open <-> Close, they are never both useful at once), a separate Stop, and a
// countdown while the door is held open. An Open from here holds the door for 5 minutes
// (DOOR_REMOTE_HOLD_S on the gateway) or until Close, or until a car parks or leaves.
export default function DoorControl({ data: d, door, ready, pending, message, receivedAt, now, command }) {
  const open = ['Open', 'Opening'].includes(door);
  const busy = pending && pending.action !== 'stop';
  const action = open ? 'close' : 'open';
  // Countdown from the last telemetry, continued locally between the 3 s heartbeats.
  const left = door === 'Open' && d.autoCloseInS != null
    ? Math.max(0, d.autoCloseInS - (now - (receivedAt || now)) / 1000)
    : null;
  // The hall sensor only reports how well a closed door is shut; it never changes the door's state.
  const notShut = door === 'Closed' && d.doorClosed === false;
  const tone = door === 'Fault' ? 'danger' : notShut || ['Unknown', 'Stopped'].includes(door) ? 'warn' : 'good';
  const sensor = door === 'Closed'
    ? d.doorClosed === true ? 'Hall sensor ยืนยัน: ปิดสนิท'
      : notShut ? '⚠ ปิดไม่สนิท: hall sensor ไม่เจอแม่เหล็ก ตรวจว่ามีอะไรขวางบานประตู'
        : 'ยืนยันจากมุม servo (ไม่ได้ต่อ hall sensor)'
    : door === 'Stopped' ? 'กดเปิดหรือปิดเพื่อทำงานต่อ'
      : door === 'Fault' ? 'ตรวจที่ตัวเครื่อง แล้วรีสตาร์ท Gateway'
        : door === 'Open' ? 'servo อยู่ที่มุมเปิด'
          : ['Opening', 'Closing'].includes(door) ? 'ประตูกำลังเคลื่อนที่ช้า ๆ กดหยุดได้ทุกเมื่อ'
            : 'รอข้อมูลจาก Gateway';
  const status = pending
    ? `กำลัง${ACTION_LABELS[pending.action] || pending.action}… ${pending.accepted ? 'Gateway รับคำสั่งแล้ว' : pending.received ? 'Gateway ได้รับคำสั่งแล้ว' : 'รอ Gateway ตอบ'}`
    : message || 'พร้อมรับคำสั่ง';

  return (
    <article id="door" className="card control-card">
      <div className="card-heading">
        <div><span className="eyebrow">ประตูโรงจอดรถ</span><h2>ควบคุมประตู</h2></div>
        <Badge tone={tone}>{notShut ? 'ปิดไม่สนิท' : DOORS[door]}</Badge>
      </div>
      <div className="door-status-board">
        <div className={`status-orb ${door === 'Fault' ? 'fault' : open ? 'open' : ''}`}>
          <span>{door === 'Open' ? 'เปิด' : door === 'Closed' ? 'ปิด' : door === 'Opening' ? '↑' : door === 'Closing' ? '↓' : '…'}</span>
        </div>
        <div>
          <strong>{DOORS[door]}</strong>
          <span>{sensor}</span>
        </div>
      </div>

      {door === 'Open' && (
        <div className="hold-panel" role="status" aria-live="polite">
          {d.waitingForCar && left != null
            ? <><strong>รอรถเข้า/ออก</strong><span>ปิดเองเมื่อรถจอดหรือออก หรือในอีก {mmss(left)}</span></>
            : left == null
              ? <><strong>เปิดค้างไว้</strong><span>ไม่ปิดเอง · กดปิดประตูเมื่อพร้อม</span></>
              : left < 1
                ? <><strong>กำลังจะปิด</strong><span>รอให้หน้าประตูว่างก่อน</span></>
                : <><strong>ปิดอัตโนมัติใน {mmss(left)}</strong><span>{REASONS[d.holdReason] || 'เปิดอยู่'}</span></>}
          {left != null && d.holdReason === 'remote' && (
            <button type="button" className="text-button" disabled={!ready || busy} onClick={() => command('open')}>
              ต่อเวลา 5 นาที
            </button>
          )}
        </div>
      )}

      <div className="controls toggle">
        <button
          className={open ? 'secondary big' : 'primary big'}
          disabled={!ready || door === 'Fault' || busy}
          onClick={() => command(action)}
          aria-label={open ? 'ปิดประตู' : 'เปิดประตูค้างไว้ 5 นาที'}
        >
          {busy ? `กำลัง${ACTION_LABELS[pending.action]}…` : open ? 'ปิดประตู' : 'เปิดประตู'}
          {!busy && !open && <small>ค้างไว้ 5 นาที</small>}
        </button>
        <button className="stop" disabled={!ready} onClick={() => command('stop')}>หยุด</button>
      </div>
      <div className="command-message" role="status" aria-live="polite">{status}</div>
    </article>
  );
}

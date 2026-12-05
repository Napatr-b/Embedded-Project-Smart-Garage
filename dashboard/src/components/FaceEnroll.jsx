import { useRef, useState } from 'react';
import EnrollGuide from './EnrollGuide.jsx';
import { createVoice } from '../services/voice.js';

const NAME = /^[a-z0-9_-]{1,32}$/;

// Register a new face from the dashboard. The gateway guides the person in front of the camera through
// three poses (straight, one side, the other side) with a countdown before each, and reports each step
// here. Face data stays on the gateway (gateway-pi/faces/); only names come back.
// While it runs, EnrollGuide covers the screen and speaks each step (the person looks at the camera).
export default function FaceEnroll({ ready, enrolled, face, onCommand }) {
  const [name, setName] = useState('');
  const [closed, setClosed] = useState(null); // commandId of a finished enrollment whose guide was closed
  const voice = useRef(null);
  voice.current = voice.current || createVoice();
  const guide = face?.action === 'enroll' && face.commandId && closed !== face.commandId;
  const busy = face?.action === 'enroll' && ['sent', 'received', 'accepted'].includes(face.status);
  const taken = enrolled?.includes(name);
  const valid = NAME.test(name) && !taken;

  const start = (e) => {
    e.preventDefault();
    if (!(valid && ready && !busy)) return;
    voice.current.unlock(); // sound is only allowed after a click
    onCommand('enroll', name);
  };
  const remove = (who) => {
    if (window.confirm(`ลบใบหน้าของ ${who} ออกจากระบบ? ประตูจะไม่เปิดให้คนนี้อีก`))
      onCommand('delete_face', who);
  };

  return (
    <article className="card enroll-card">
      {guide && (
        <EnrollGuide
          face={face}
          voice={voice.current}
          onCancel={() => onCommand('cancel_enroll', face.name)}
          onClose={() => setClosed(face.commandId)}
        />
      )}
      <div className="card-heading">
        <div>
          <span className="eyebrow">ลงทะเบียนใบหน้า</span>
          <h2>ผู้ใช้ที่เปิดประตูได้</h2>
        </div>
        <span className="subtle">{enrolled ? `${enrolled.length} คน` : '—'}</span>
      </div>
      <form className="enroll-form" onSubmit={start}>
        <input
          aria-label="ชื่อผู้ใช้ใหม่"
          placeholder="ชื่อ (a-z, 0-9, - _)"
          value={name}
          maxLength={32}
          onChange={(e) => setName(e.target.value.toLowerCase().trim())}
          disabled={busy}
        />
        {busy ? (
          <button type="button" className="secondary" onClick={() => onCommand('cancel_enroll', face.name)}>
            ยกเลิก
          </button>
        ) : (
          <button type="submit" className="primary" disabled={!ready || !valid}>
            เริ่มลงทะเบียน
          </button>
        )}
      </form>
      {taken && <p className="enroll-note">ชื่อนี้มีอยู่แล้ว ลบก่อนถ้าต้องการลงทะเบียนใหม่</p>}
      {face && (
        <p className={`enroll-status ${face.status === 'rejected' ? 'bad' : face.status === 'completed' ? 'good' : ''}`}
           role="status" aria-live="polite">
          {face.message}
        </p>
      )}
      <ul className="enroll-list">
        {(enrolled || []).map((who) => (
          <li key={who}>
            <span>{who}</span>
            <button type="button" className="text-button" disabled={!ready || busy} onClick={() => remove(who)}>
              ลบ
            </button>
          </li>
        ))}
        {enrolled && !enrolled.length && <li className="empty">ยังไม่มีผู้ใช้</li>}
        {!enrolled && <li className="empty">รอข้อมูลจาก Gateway</li>}
      </ul>
      <ol className="enroll-how">
        <li>วางจอนี้ไว้ข้างกล้องและเปิดเสียง</li>
        <li>กดเริ่ม แล้วทำตามเสียง: มองตรง → หันซ้าย → หันขวา</li>
        <li>ได้ยินเสียง "ติ๊ก" แปลว่าถ่ายรูปแล้ว ใช้เวลาประมาณ 20 วินาที</li>
      </ol>
      <small className="enroll-privacy">
        ข้อมูลใบหน้าเก็บไว้บน Gateway เท่านั้น ควรขอความยินยอมก่อนลงทะเบียน
      </small>
    </article>
  );
}

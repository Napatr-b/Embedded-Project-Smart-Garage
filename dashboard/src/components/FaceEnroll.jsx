import { useState } from 'react';

const NAME = /^[a-z0-9_-]{1,32}$/;

// Register a new face from the dashboard. The gateway guides the person in front of the camera through
// three poses (straight, one side, the other side) with a countdown before each, and reports each step
// here. Face data stays on the gateway (gateway-pi/faces/); only names come back.
export default function FaceEnroll({ ready, enrolled, face, onCommand }) {
  const [name, setName] = useState('');
  const busy = face?.action === 'enroll' && ['sent', 'received', 'accepted'].includes(face.status);
  const taken = enrolled?.includes(name);
  const valid = NAME.test(name) && !taken;

  const start = (e) => {
    e.preventDefault();
    if (valid && ready && !busy) onCommand('enroll', name);
  };
  const remove = (who) => {
    if (window.confirm(`ลบใบหน้าของ ${who} ออกจากระบบ? ประตูจะไม่เปิดให้คนนี้อีก`))
      onCommand('delete_face', who);
  };

  return (
    <article className="card enroll-card">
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
      <small className="enroll-privacy">
        ให้คนที่ลงทะเบียนยืนหน้ากล้องและทำตามขั้นตอน ข้อมูลใบหน้าเก็บไว้บน Gateway เท่านั้น ควรขอความยินยอมก่อนลงทะเบียน
      </small>
    </article>
  );
}

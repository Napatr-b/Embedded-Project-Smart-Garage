import { thaiTime } from './Common.jsx';
// Thai labels for known gateway event types; unknown types are shown as sent.
const LABELS = {
  FACE_MATCHED: 'ใบหน้าตรงกับผู้ใช้',
  FACE_UNKNOWN: 'ใบหน้าไม่รู้จัก',
  DOOR_OPENED: 'ประตูเปิด',
  DOOR_CLOSED: 'ประตูปิด',
  DOOR_LEFT_OPEN: 'ประตูเปิดค้าง',
  FAULT: 'ขัดข้อง',
  NODE_OFFLINE: 'Sensor Node ออฟไลน์',
  OCCUPANCY_CHANGED: 'สถานะช่องจอดเปลี่ยน',
  COMMAND_ACCEPTED: 'รับคำสั่ง',
};
export default function EventLog({ events, source }) {
  return (
    <section className="panel event-panel" id="events">
      <div className="section-head">
        <div>
          <span className="eyebrow">ACTIVITY LOG</span>
          <h2>ประวัติเหตุการณ์</h2>
        </div>
        <span className="badge neutral">{events.length} รายการ</span>
      </div>
      <p className="subtle">{source}</p>
      <div className="table-wrap">
        <table>
          <thead>
            <tr>
              <th>เวลา (กรุงเทพฯ)</th>
              <th>ประเภท</th>
              <th>รายละเอียด</th>
            </tr>
          </thead>
          <tbody>
            {events.map((e) => (
              <tr key={e.id}>
                <td className="nowrap">{thaiTime(e.timestamp)}</td>
                <td>
                  <span className="event-type" title={e.type}>
                    {LABELS[e.type] || e.type}
                  </span>
                </td>
                <td>
                  {e.message}
                  {e.imageUrl && (
                    <>
                      {' '}
                      <a href={e.imageUrl} target="_blank" rel="noreferrer">
                        ดูภาพ
                      </a>
                    </>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        {!events.length && <p className="empty">ยังไม่มีเหตุการณ์</p>}
      </div>
    </section>
  );
}

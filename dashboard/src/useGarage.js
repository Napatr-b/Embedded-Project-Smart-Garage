import { useEffect, useRef, useState } from 'react';
import { createDemo } from './services/demo.js';

import {
  mockHistoryAdapter,
  unconfiguredHistoryAdapter,
} from './services/history.js';
import {
  canCommand,
  fresh,
  CommandTracker,
  acceptTelemetry,
} from './services/protocol.js';
// Plain-language reasons for the gateway's rejection codes (gateway-pi/door.py, mqtt_link.py).
const REJECT_REASONS = {
  doorway_blocked: 'มีคนหรือการเคลื่อนไหวหน้าประตู จึงยังไม่ปิด (กฎความปลอดภัย)',
  actuator_disabled_no_wiring_or_feedback: 'Gateway ยังไม่ได้เปิดใช้ servo (DOOR_SERVO_DRIVER=none)',
  fault_or_unknown_requires_local_inspection: 'ประตูอยู่ในสถานะขัดข้อง ตรวจที่ตัวเครื่องแล้วรีสตาร์ท Gateway',
  superseded_by_command: 'ถูกแทนด้วยคำสั่งใหม่',
  movement_timeout: 'ประตูเคลื่อนที่ไม่เสร็จในเวลาที่กำหนด',
  hall_sensor_did_not_confirm_closed: 'เซนเซอร์ไม่ยืนยันว่าประตูปิดสนิท',
  expired_or_future_command: 'คำสั่งหมดอายุหรือเวลาไม่ตรง (ตรวจนาฬิกาเครื่อง)',
  duplicate_command: 'คำสั่งซ้ำ',
  stale_command: 'คำสั่งเก่า',
  retained_command: 'คำสั่งแบบ retained ไม่อนุญาต',
  wrong_device_or_version: 'คำสั่งไม่ตรงกับอุปกรณ์',
  invalid_command: 'คำสั่งไม่ถูกต้อง',
  invalid_name: 'ชื่อต้องเป็น a-z 0-9 - _ ไม่เกิน 32 ตัว',
  enrollment_already_running: 'กำลังลงทะเบียนคนอื่นอยู่',
  camera_off: 'Gateway ไม่ได้เปิดกล้อง',
  not_enrolled: 'ไม่มีชื่อนี้ในระบบ',
  enroll_failed: 'ลงทะเบียนไม่สำเร็จ',
};
const initial = () => ({
  broker: 'connecting',
  online: false,
  statusAt: null,
  telemetryAt: null,
  receivedAt: null,
  data: {},
  doorPosition: null,
  events: [],
  samples: [],
  source: 'กำลังโหลด',
  pending: null,
  message: '',
  // Face enrollment / removal requested from this page: { commandId, action, name, status, message }
  face: null,
});
export function useGarage(mode, reset, login = null) {
  const [state, setState] = useState(initial),
    [now, setNow] = useState(Date.now());
  const clockOffset = useRef(0); // gateway clock minus browser clock (ms), from telemetry timestamps
  const current = useRef(initial()),
    service = useRef(null),
    tracker = useRef(null);
  useEffect(() => {
    let active = true;
    current.current = initial();
    tracker.current = new CommandTracker();
    setState(current.current);
    const update = (fn) => {
      if (!active) return;
      current.current = fn(current.current);
      setState({ ...current.current });
    };
    // Events with an eventId seen before update that entry instead of adding a new one: the gateway
    // reports a face at once, then sends the same event again with the photo link once it is uploaded.
    const addEvent = (s, p) => {
      if (p.eventId) {
        const i = s.events.findIndex((x) => x.eventId === p.eventId);
        if (i >= 0) {
          const events = [...s.events];
          events[i] = { ...events[i], ...p, id: events[i].id };
          return { ...s, events };
        }
      }
      return {
        ...s,
        events: [{ ...p, id: crypto.randomUUID() }, ...s.events].slice(0, 100),
      };
    };
    const emit = (e) =>
      update((s) => {
        const p = e.payload;
        if (e.kind === 'broker')
          return {
            ...s,
            broker: e.value,
            online: e.value === 'connected' ? s.online : false,
            statusAt: e.value === 'connected' ? s.statusAt : null,
            message: e.message || s.message,
          };
        if (e.kind === 'error')
          return addEvent(
            { ...s, message: e.message },
            {
              timestamp: new Date().toISOString(),
              type: 'ERROR',
              message: e.message,
            },
          );
        if (e.kind === 'status') {
          if (p.online === false)
            return { ...s, online: false, statusAt: Date.now() };
          const t = Date.parse(p.timestamp);
          if (!fresh(t) || t < (s.statusAt ?? 0)) return s;
          return { ...s, online: p.online, statusAt: t };
        }
        if (e.kind === 'telemetry') {
          const t = Date.parse(p.timestamp);
          // Telemetry is stamped just before sending, so this is the clock difference minus network
          // delay (a few hundred ms): close enough for the 8 s command window.
          if (Number.isFinite(t)) clockOffset.current = t - Date.now();
          if (
            mode === 'mqtt'
              ? !acceptTelemetry(p, s.data)
              : !fresh(t) || t < (s.telemetryAt ?? 0)
          )
            return s;
          const done = tracker.current.state(p);
          return {
            ...s,
            data: p,
            // Target position for the door drawing. Opening/Closing jump to the
            // end position and the CSS transition animates the swing.
            doorPosition: Number.isFinite(p.doorPosition)
              ? p.doorPosition
              : ['Open', 'Opening'].includes(p.door)
                ? 100
                : ['Closed', 'Closing'].includes(p.door)
                  ? 0
                  : s.doorPosition,
            telemetryAt: t,
            receivedAt: Date.now(),
            samples:
              !s.samples.length ||
              t - Date.parse(s.samples.at(-1).timestamp) >= 3000
                ? [...s.samples, p].slice(-40)
                : s.samples,
            pending: tracker.current.pending
              ? { ...tracker.current.pending }
              : null,
            message: done ? 'Gateway ยืนยันสถานะตามคำสั่งแล้ว' : s.message,
          };
        }
        if (e.kind === 'ack') {
          if (mode === 'mqtt' && !fresh(Date.parse(p.timestamp))) return s;
          if (s.face && p.commandId === s.face.commandId) {
            const reason = REJECT_REASONS[p.reason] || p.reason;
            return {
              ...s,
              face: {
                ...s.face,
                status: p.status,
                message:
                  p.status === 'rejected'
                    ? `ไม่สำเร็จ: ${reason || 'ไม่ระบุเหตุผล'}`
                    : p.status === 'completed' && s.face.action === 'delete_face'
                      ? `ลบ ${s.face.name} แล้ว`
                      : s.face.message,
              },
            };
          }
          const result = tracker.current.ack(p);
          return {
            ...s,
            pending: tracker.current.pending
              ? { ...tracker.current.pending }
              : null,
            message:
              result === 'completed'
                ? 'Gateway ยืนยันว่าดำเนินคำสั่งแล้ว'
                : result === 'rejected'
                  ? `Gateway ปฏิเสธคำสั่ง: ${REJECT_REASONS[p.reason] || p.reason || 'ไม่ระบุเหตุผล'}`
                  : s.message,
          };
        }
        if (e.kind === 'event') {
          // Enrollment steps and hints for the request made from this page.
          if (s.face && p.commandId === s.face.commandId && p.type.startsWith('ENROLL_'))
            return { ...s, face: { ...s.face, message: p.message, step: p.type } };
          return addEvent(s, p);
        }
        return s;
      });
    if (mode === 'demo') service.current = createDemo(emit);
    else
      import('./services/mqtt.js')
        .then(({ createMqtt, readConfig }) => {
          if (!active) return;
          const config = readConfig(import.meta.env);
          if (!config.error && !config.localTest && !login) {
            emit({ kind: 'broker', value: 'login_required' });
            return;
          }
          service.current = createMqtt(emit, config, undefined, login);
        })
        .catch(() => {
          if (active)
            emit({
              kind: 'broker',
              value: 'error',
              message: 'โหลด MQTT service ไม่สำเร็จ',
            });
        });
    const adapter =
      mode === 'demo' ? mockHistoryAdapter : unconfiguredHistoryAdapter;
    adapter
      .load()
      .then((h) =>
        update((s) => ({
          ...s,
          source: h.source,
          events: [...s.events, ...h.events]
            .sort((a, b) => Date.parse(b.timestamp) - Date.parse(a.timestamp))
            .slice(0, 100),
          samples: [...h.samples, ...s.samples].slice(-40),
        })),
      )
      .catch(() => update((s) => ({ ...s, message: 'โหลดประวัติไม่สำเร็จ' })));
    const timer = setInterval(() => {
      setNow(Date.now());
      if (tracker.current.expire())
        update((s) =>
          addEvent(
            {
              ...s,
              pending: null,
              message: 'หมดเวลารอ Gateway • ไม่ทราบผลคำสั่ง ตรวจสถานะก่อนสั่งใหม่',
            },
            {
              timestamp: new Date().toISOString(),
              type: 'TIMEOUT',
              message: 'ไม่ได้รับการยืนยันภายใน 8 วินาที • ไม่มีการส่งซ้ำ',
            },
          ),
        );
    }, 1000); // freshness + command timeout only; the door animates with CSS
    return () => {
      active = false;
      clearInterval(timer);
      service.current?.close();
      service.current = null;
    };
  }, [mode, reset, login]);
  function command(action) {
    if (!canCommand(current.current)) {
      setState((s) => ({ ...s, message: 'ส่งไม่ได้: Gateway ออฟไลน์หรือข้อมูลเก่า' }));
      return;
    }
    // Unknown (null) is allowed: without the hall sensor a closed door reads as Unknown. The gateway
    // checks every command against its own safety rules and answers with an ack either way.
    if (action !== 'stop' && current.current.data.door === 'Fault') return;
    try {
      const c = tracker.current.start(action);
      current.current = {
        ...current.current,
        pending: { ...c },
        message: 'ส่งคำสั่งแล้ว • รอ Gateway ยืนยัน',
      };
      setState(current.current);
      service.current.command({
        commandId: c.commandId,
        action,
        // Stamped in the gateway's clock (offset learned from its telemetry), so a laptop clock that is
        // a few seconds off does not get every command rejected as expired_or_future_command.
        timestamp: new Date(Date.now() + clockOffset.current).toISOString(),
      });
    } catch (error) {
      tracker.current.pending = null;
      current.current = {
        ...current.current,
        pending: null,
        message: error.message,
      };
      setState(current.current);
    }
  }
  // Face enrollment (enroll / delete_face / cancel_enroll). Separate from the door command tracker:
  // enrollment takes about 20 s and reports progress as events with the same commandId.
  function faceCommand(action, name) {
    if (!canCommand(current.current)) {
      setState((s) => ({ ...s, message: 'ส่งไม่ได้: Gateway ออฟไลน์หรือข้อมูลเก่า' }));
      return;
    }
    const commandId = globalThis.crypto.randomUUID();
    try {
      service.current.command({
        commandId,
        action,
        name,
        timestamp: new Date(Date.now() + clockOffset.current).toISOString(),
      });
      current.current = {
        ...current.current,
        face: {
          commandId,
          action,
          name,
          status: 'sent',
          message:
            action === 'enroll'
              ? 'ส่งคำขอแล้ว ยืนหน้ากล้อง ห่างประมาณ 0.5–1 เมตร'
              : action === 'delete_face'
                ? `กำลังลบ ${name}`
                : 'ยกเลิกแล้ว',
        },
      };
      setState(current.current);
    } catch (error) {
      setState((s) => ({ ...s, face: { action, name, status: 'rejected', message: error.message } }));
    }
  }
  return {
    state,
    now,
    command,
    faceCommand,
    simulate: (action) => service.current?.simulate?.(action),
  };
}

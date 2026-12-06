// LDR raw ADC value (0-4095 on the ESP32) -> brightness 0-100 %, plus a word people understand.
// Which way the number moves in the dark depends on the wiring: the gateway sends ldrDarkIsHigh
// (LDR_DARK_IS_HIGH in its .env, same as sensor-node/include/config.h).
const ADC_MAX = 4095;

export function lightPercent(raw, darkIsHigh = false) {
  if (typeof raw !== 'number' || !Number.isFinite(raw)) return null;
  const share = Math.min(1, Math.max(0, raw / ADC_MAX));
  return Math.round((darkIsHigh ? 1 - share : share) * 100);
}

export function lightLabel(pct) {
  if (pct == null) return 'ไม่มีข้อมูล';
  if (pct >= 60) return 'สว่าง';
  if (pct >= 25) return 'สลัว';
  return 'มืด';
}

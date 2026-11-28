// Interface: adapter.load() -> Promise<{events, samples, source}>

export const mockHistoryAdapter = {
  async load() {
    const now = Date.now();
    return {
      source: 'ข้อมูลตัวอย่างในหน่วยความจำ',
      events: [
        {
          id: 's1',
          timestamp: new Date(now - 120000).toISOString(),
          type: 'FACE_MATCHED',
          message: 'ตัวอย่าง: ใบหน้าตรงกับผู้ใช้ที่ลงทะเบียน',
        },
        {
          id: 's2',
          timestamp: new Date(now - 60000).toISOString(),
          type: 'DOOR_CLOSED',
          message: 'ตัวอย่าง: Hall sensor ยืนยันประตูปิด',
        },
      ],
      samples: Array.from({ length: 20 }, (_, i) => ({
        timestamp: new Date(now - (20 - i) * 5000).toISOString(),
        temperature: 29 + Math.sin(i / 4) * 0.6,
        humidity: 63 + Math.cos(i / 5) * 2,
      })),
    };
  },
};
export const unconfiguredHistoryAdapter = {
  async load() {
    return {
      source: 'เหตุการณ์จาก MQTT ตั้งแต่เปิดหน้านี้',
      events: [],
      samples: [],
    };
  },
};

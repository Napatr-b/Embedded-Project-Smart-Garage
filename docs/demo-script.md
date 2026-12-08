# บทสาธิต Smart Garage (ประมาณ 5 นาที)

**เตรียมก่อนเริ่ม**
- Pi: `sudo systemctl status smart-garage` ต้องเป็น `active (running)` (หรือรัน `python3 gateway-pi/gateway.py` เอง)
- Servo ใช้ไฟ 5 V แยก (ไม่ใช้ขา 5 V ของ Pi) GND ต่อร่วมกับ Pi
- Sensor node เสียบไฟแล้ว เปิด serial monitor ไว้อีกจอ (`pio device monitor`) เพื่อโชว์ log ของ FreeRTOS
- Dashboard (Vercel) เปิดบนโน้ตบุ๊ก login MQTT แล้ว เปิด Discord channel ไว้บนมือถือ
- ลงทะเบียนหน้าคนที่จะสาธิตไว้แล้ว

## 1. ภาพรวม (30 วิ)
ชี้แผนภาพใน README: sensor node (ESP32-S3) → Wi-Fi UDP + CRC + ACK → Raspberry Pi 5 → MQTT over TLS / HTTPS → EMQX, Supabase, dashboard, Discord

## 2. เปิดประตูด้วยใบหน้า (M4, E7) (1 นาที)
1. คนที่ลงทะเบียนเดินเข้าหน้ากล้อง → ประตูเปิด, dashboard ขึ้นชื่อและรูป
2. ประตูปิดเองหลังหมดเวลา (servo ค่อย ๆ เคลื่อน), hall sensor รายงาน "ปิดสนิท"
3. คนที่ไม่ได้ลงทะเบียนเข้าหน้ากล้อง → ประตูไม่เปิด, Discord ส่งรูป "unknown" (M6); กด ✅ ใน Discord เพื่อเปิดได้

## 3. ควบคุมจาก dashboard (M7) (1 นาที)
1. กด **เปิด** → ประตูเปิดค้าง 5 นาที มีนับถอยหลัง, กด **ปิด** → ปิด
2. กดเปิดแล้วกด **หยุด** ระหว่างเคลื่อน → servo หยุดทันที (safe stop)
3. ชี้สถานะคำสั่ง received → accepted → completed

## 4. ช่องจอดและสภาพแวดล้อม (M1, M5) (1 นาที)
1. วางรถของเล่นใต้ HC-SR04 → การ์ดช่องจอดเปลี่ยนเป็น "มีรถ" หลังยืนยัน 3 ครั้ง, นำออก → "ว่าง"
2. ปิด LDR ด้วยมือ → ไฟ RGB สีขาวติดทันที (light_task), dashboard แสดงไฟเปิด
3. ชี้อุณหภูมิ/ความชื้น และกราฟ 24 ชม. (ข้อมูลจาก Supabase `sensor_readings`)

## 5. Embedded depth (E1, E2, E4) (1 นาที)
1. Serial monitor: ชี้บรรทัด `[link] ... ACK (tries=1)` และ `[rtos] free stack: sensor=… light=… link=…` (3 tasks)
2. กดปุ่ม **BOOT** บน ESP32-S3 → ไฟกะพริบฟ้า 2 ครั้ง และค่าใหม่ส่งทันที (ISR → task notification)
3. ปิด hotspot ของ node ~20 วิ แล้วเปิด → node ต่อใหม่เอง, Pi log แสดง node ONLINE อีกครั้ง
4. ถอด Wi-Fi ของ Pi สักครู่ → ข้อมูลเข้า SQLite outbox แล้วอัปโหลดย้อนหลังเมื่อกลับมา

## 6. Scalability (ถ้ามีเวลา, 30 วิ)
รัน `python3 tools/fake_node.py` เป็น node 2 และ 3 → Pi log แสดง node 1, 2, 3 ออนไลน์พร้อมกัน

## ถ้ามีปัญหาระหว่างเดโม
- Pi รีบูตเองตอนประตูขยับ: servo ดึงไฟจาก Pi, ตรวจว่าใช้ไฟแยก
- ไม่มีค่าจาก node: ดู serial monitor ว่า `[link] gateway found` และอยู่ hotspot เดียวกับ Pi
- ทดสอบทีละชิ้น: `gateway-pi/bench/`

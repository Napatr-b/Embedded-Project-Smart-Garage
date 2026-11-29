# Smart Garage · ตั้งค่าช่องจอดรถ

Ultrasonic บน Sensor Node ส่งระยะให้ Raspberry Pi Gateway เมื่อสถานะเปลี่ยน Gateway ส่งเหตุการณ์ไปที่ `POST /api/parking` ผ่าน HTTPS เพื่อบันทึกลง Supabase PostgreSQL แม้ไม่มีใครเปิด Dashboard Dashboard อ่าน `GET /api/parking` ทุก 5 วินาทีและแสดงในการ์ดพื้นที่จอดรถพร้อมเวลาไทย

## สร้าง Supabase project และใช้ migration

1. สร้างโปรเจกต์ใน Supabase และเปิด Data API สำหรับ schema `public`
2. ใน **SQL Editor** ของโปรเจกต์ที่ต้องการใช้ ให้วางและรัน [SQL migration](../supabase/migrations/20261118000000_smart_garage.sql) หนึ่งครั้ง เพื่อสร้าง `garage_events`, `sensor_readings` และ `door_commands` พร้อมเปิด RLS และกำหนดสิทธิ์ Backend
3. คัดลอก Project URL และ Secret key แบบ `sb_secret_…` จาก Data API และ API Keys ตามลำดับ [คู่มือ Supabase API Keys](https://supabase.com/docs/guides/getting-started/api-keys)

Backend บันทึกเหตุการณ์ `OCCUPANCY_CHANGED` ด้วย `source=ULTRASONIC` และสถานะที่ Gateway วัดได้ใน `state_to` โดยเว้น `state_from`, `reason_code` และ `command_id` ไว้ ตารางเซนเซอร์และคำสั่งประตูเตรียมไว้สำหรับเพิ่มการบันทึกภายหลัง

## ตั้งค่าเว็บและ deploy

ใช้ Node.js 22 จากโฟลเดอร์ `dashboard` รัน `npm.cmd ci` แล้วคัดลอก `.env.example` เป็น `.env.local`

| ตัวแปร Backend | ค่า |
| --- | --- |
| `SUPABASE_URL` | Project URL เช่น `https://PROJECT_REF.supabase.co` |
| `SUPABASE_SECRET_KEY` | Secret key ของโปรเจกต์ |
| `PARKING_GATEWAY_ID` | รหัสเดียวกับ device ID ของ Gateway ค่าเริ่มต้นคือ `garage-01` |
| `PARKING_DEVICE_TOKEN` | ค่าสุ่มที่ตรงกับ token ใน `.env` ของ Gateway |

รัน `npm.cmd run dev` แล้วเปิด URL ที่ Vite แสดง สำหรับทดสอบโดยไม่ใช้ Supabase ให้ตั้ง `PARKING_MOCK=1` และตั้ง device token ไว้ด้วย ข้อมูลจำลองอยู่ในหน่วยความจำและหายเมื่อรีสตาร์ต Vite

บน Vercel ตั้ง **Root Directory** เป็น `dashboard` ใช้ Vite preset และตั้งตัวแปร Backend ทั้งสี่ใน Project Environment Variables เก็บ secret ฝั่งเซิร์ฟเวอร์ ห้ามตั้งชื่อขึ้นต้นด้วย `VITE_` หรือ commit ไฟล์ตั้งค่าจริง

## สิ่งที่ Gateway (Raspberry Pi) ต้องทำ

1. รับระยะจาก Ultrasonic บน Sensor Node ผ่าน node link ([protocol.md](protocol.md)) ติดตั้งเซนเซอร์ให้มีพื้นผิวสะท้อนคลื่นกลับเมื่อช่องจอดว่าง
2. ตัดสินสถานะแบบมี hysteresis: มีรถเมื่อได้ ≤ 60 ซม. ต่อเนื่อง 3 ค่า และว่างเมื่อได้ ≥ 80 ซม. ต่อเนื่อง 3 ค่า (ปรับให้ตรงกับหน้างาน)
3. ส่ง `POST /api/parking` ผ่าน HTTPS พร้อม device token ใน `.env` ของ Pi (ไม่ commit) เมื่อสถานะเปลี่ยน หลังเวลา sync แล้วเท่านั้น
4. ถ้าส่งไม่สำเร็จ (ไม่ได้ HTTP 200/201) ให้เก็บใน SQLite แล้วส่งซ้ำเมื่อกลับมาออนไลน์ (E4)

Gateway ESP32-S3 เดิมที่ทำหน้าที่นี้ถูกลบออกแล้ว ดูโค้ดเดิมได้ที่ git tag `esp32s3-gateway` (`gateway/src/parking.cpp`)

## ทดสอบ API

จาก `dashboard` ใช้ `npm.cmd test` และ `npm.cmd run build` สำหรับทดสอบ HTTP ให้ตั้ง `PARKING_MOCK=1` และ `PARKING_DEVICE_TOKEN=local-mvp-token` ใน `.env.local` ก่อนเปิด Vite แล้วรันตัวอย่างนี้ใน PowerShell อีกหน้าต่าง หากทดสอบกับ Supabase ให้ใช้โปรเจกต์ทดสอบและปรับ URL, token และ Gateway ให้ตรงกับระบบนั้น

```powershell
$url = 'http://127.0.0.1:5173/api/parking'
$headers = @{ Authorization = 'Bearer local-mvp-token' }
$now = [DateTimeOffset]::UtcNow
function Send-Parking($eventId, $occupied, $time) {
  $body = @{
    event_id = $eventId
    gateway_id = 'garage-01'
    occupied = $occupied
    occurred_at = $time.UtcDateTime.ToString('yyyy-MM-ddTHH:mm:ss.fffZ')
  } | ConvertTo-Json
  Invoke-RestMethod $url -Method Post -Headers $headers -ContentType 'application/json' -Body $body
}

$entryId = [guid]::NewGuid().ToString()
$exitId = [guid]::NewGuid().ToString()
$olderId = [guid]::NewGuid().ToString()
Send-Parking $entryId $true ($now.AddSeconds(-1))
Invoke-RestMethod $url
Send-Parking $exitId $false $now
Send-Parking $exitId $false $now
Send-Parking $olderId $true ($now.AddSeconds(-2))
Invoke-RestMethod $url
```

GET ครั้งแรกคืน `OCCUPIED` และครั้งสุดท้ายคืน `VACANT` โดยหน้าเว็บแสดง “ว่าง” ภายในรอบ polling เหตุการณ์ใหม่คืน HTTP 201 เหตุการณ์เดิมคืน 200 พร้อม `duplicate: true` และ ID เดิมที่เปลี่ยนข้อมูลคืน 409 ตรวจใน `garage_events` ด้วย ID ทั้งสาม ควรพบ 3 แถว

`occurred_at` รับ ISO 8601 แบบมี timezone และทศนิยมวินาทีสูงสุด 6 หลัก GET อ่านเฉพาะ Gateway ที่ตั้งไว้ เรียงตาม `occurred_at` ล่าสุด ตามด้วย `ingested_at` และ `event_id` เมื่อเวลาเท่ากัน ถ้ายังไม่มีเหตุการณ์จะคืน `UNKNOWN` และแสดง “ยังไม่มีข้อมูล”

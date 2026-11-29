# Smart Garage: CEDT Embedded Systems Final Project 2026

Miniature smart garage: a top-hinged door that swings open for enrolled faces (Face Recognition on a Raspberry Pi 5 gateway with a USB webcam), bay occupancy sensing, automatic lighting, environmental logging to the cloud, a web dashboard and LINE alerts.

Current design: [docs/Smart_Garage_Handoff.md](docs/Smart_Garage_Handoff.md) · Plan and schedule: [docs/PLAN.md](docs/PLAN.md)

## เริ่มใช้งานระบบจอดรถ

1. สร้าง Supabase project แล้วรัน [SQL migration](supabase/migrations/20261118000000_smart_garage.sql) ใน SQL Editor ของโปรเจกต์ที่ตั้งใจใช้
2. คัดลอก `dashboard/.env.example` เป็น `.env.local` ตั้ง `SUPABASE_URL`, `SUPABASE_SECRET_KEY`, `PARKING_GATEWAY_ID` และ `PARKING_DEVICE_TOKEN` รัน `npm.cmd ci` และ `npm.cmd run dev` จาก `dashboard`
3. เมื่อ deploy เว็บบน Vercel ให้ตั้ง Root Directory เป็น `dashboard` และเก็บค่าฝั่ง Backend ใน Project Environment Variables Gateway ส่งเหตุการณ์ไปที่ HTTPS URL ที่ลงท้ายด้วย `/api/parking` พร้อม device token ที่ตรงกับ Backend
4. ใช้ `npm.cmd test` และ `npm.cmd run build` จาก `dashboard` แล้วทดลองส่งรถเข้า รถออก เหตุการณ์ซ้ำ และเหตุการณ์ย้อนหลังตาม [คู่มือตั้งค่าและทดสอบ API](docs/parking-mvp.md)

## โครงสร้างโปรเจกต์

```
gateway-pi/     Raspberry Pi 5 gateway, Python (node link so far; see gateway-pi/README.md)
sensor-node/    ESP32 DOIT DevKit, PlatformIO + Arduino
shared/         Node <-> gateway frame protocol
cloud/          บันทึกการตั้งค่า MQTT / LINE
supabase/       PostgreSQL migrations
dashboard/      Web dashboard (Vercel)
docs/           Design handoff, proposal, protocol, pin map, test plan
```

## Getting started

1. Install VS Code + PlatformIO.
2. Open `sensor-node/` as a PlatformIO project, then Build / Upload.
3. Pi gateway and testing without the node board: `gateway-pi/README.md`.
4. Keep credentials in git-ignored files (`.env`, `config.local.h`) and commit only `*.example` templates. **Never commit secrets.**

## Team

| Member | GitHub |
|---|---|
| Patr | Napatr-b |
| Thanamas | Thanamas09 |
| bomxcopy | bomxcopy |

## Credits and AI tool declaration

- Third-party code and libraries: list here (e.g. ESP-WHO, Adafruit DHT).
- AI tools used: list tools and which parts they helped with (required by section 4.6).


## Dashboard / Gateway import

The previous ESP32-S3 gateway firmware and OV2640 camera test were removed on 29 Nov 2026; they are kept under the git tag `esp32s3-gateway`.

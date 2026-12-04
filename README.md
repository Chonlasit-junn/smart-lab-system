# Smart Lab Management System

ระบบจัดการและจองห้องปฏิบัติการ ประกอบด้วยเว็บไซต์ Backend, Frontend, Desktop Agent และ AI Gatekeeper

เอกสารนี้จัดทำสำหรับผู้รับงานต่อและใช้ทดสอบ AI/Agent ในสภาพแวดล้อมทดสอบ

## ภาพรวมระบบ

| ส่วน | หน้าที่ | ตำแหน่ง |
| --- | --- | --- |
| Backend | REST API และเชื่อมต่อ Supabase/PostgreSQL | `backend/` |
| Frontend | เว็บไซต์สำหรับผู้ใช้และ Admin | `frontend/` |
| Smart Lab Agent | ตรวจ process/active window และบันทึกการใช้โปรแกรม | `smart-lab-agent/` |
| AI Gatekeeper | ตรวจใบหน้าและ liveness/anti-spoofing จากกล้อง | `gatekeeper/` |

### ขอบเขตปัจจุบันที่ควรรู้

- Gatekeeper ใช้ MiniFASNetV2 ตรวจว่าใบหน้าเป็นคนจริงหรือภาพปลอม แล้วส่งภาพไปที่ `/gatekeeper/identify` เพื่อให้ Backend ระบุ User จาก Face Embedding
- `/gatekeeper/identify` ตรวจการอนุมัติ Guest, Ban และ Booking ก่อนอนุญาต พร้อมบันทึก `gatekeeper_scan_logs`; Agent ยังคงเป็นเจ้าของ Machine Session และ heartbeat
- ต้องรัน Migration 017 ด้วยตนเองก่อน deploy Backend ชุดนี้ ดู [Gatekeeper access](docs/GATEKEEPER_ACCESS.md)
- `/gatekeeper/scan` เดิมตอบ HTTP 410 เพื่อป้องกันการข้ามการตรวจใบหน้าและสิทธิ์
- Agent ไม่ใช่ Machine Learning แต่ใช้ process name, active-window title และรายการ blacklist จาก Backend
- การสมัครสมาชิกและการจับคู่ใบหน้าใช้ DeepFace/Facenet บน Backend ส่วนเครื่องสแกนใช้ CPU สำหรับ Liveness เท่านั้น
- ปุ่ม DEV MOCK ปิดโดยปริยาย เปิดด้วย `SMART_GATEKEEPER_DEV_MOCK=1` เฉพาะเครื่องทดสอบ และไม่แสดงผลจำลองเป็นการอนุญาตเข้าห้องจริง

## การเตรียมระบบ

ต้องมี Python 3.11, Node.js 22.12 ขึ้นไปพร้อม npm และ Database URL ของ PostgreSQL โดยห้าม commit ค่า secret ลง Git

### 1. ตั้งค่า Backend

คัดลอก [backend/.env.example](backend/.env.example) เป็น `backend/.env` แล้วกรอกค่าของระบบ ตัวอย่างค่าที่ต้องตั้งมีดังนี้

```env
SQLALCHEMY_DATABASE_URL=postgresql://<user>:<password>@<host>:5432/postgres
SECRET_KEY=<ใส่ค่า secret ของระบบ>
BREVO_API_KEY=<ใส่เมื่อทดสอบอีเมล OTP>
SENDER_EMAIL=<อีเมลผู้ส่ง>
SEED_ADMIN_PASSWORD=<ตั้งเฉพาะตอน seed บัญชี admin>
```

### 1.1 ตั้งค่า Storage รูปโปรไฟล์สำหรับ Production

ปัจจุบันโหมดเริ่มต้นสำหรับเครื่อง Local ยังใช้ `backend/runtime/uploads` เพื่อให้ทดสอบได้ทันที แต่พื้นที่ใน Container ของ Hugging Face ไม่ควรใช้เก็บรูปถาวร ให้สร้าง Bucket แบบ **Private** ใน Supabase Storage ชื่อ `profile-images` แล้วเพิ่มค่าต่อไปนี้ใน Backend/Hugging Face Secrets เท่านั้น:

```env
PROFILE_STORAGE_BACKEND=supabase
SUPABASE_URL=https://<project-ref>.supabase.co
SUPABASE_SERVICE_ROLE_KEY=<เก็บเป็น Secret ของ Backend เท่านั้น>
SUPABASE_PROFILE_BUCKET=profile-images
PROFILE_SIGNED_URL_TTL=3600
```

Backend จะอัปโหลดรูปที่ผ่านการย่อและตรวจใบหน้าแล้วไปยัง path รูปแบบ `profiles/<user_id>/avatar.jpg` และเก็บเฉพาะ path นี้ใน `users.profile_pic` ไม่เก็บ binary หรือ service-role key ใน PostgreSQL/Frontend ส่วน API จะสร้าง signed URL ชั่วคราวให้หน้าเว็บ จึงไม่ต้องเปิด Bucket เป็น Public และไม่ต้องเพิ่มคอลัมน์ใหม่

ข้อควรระวัง:

- `SUPABASE_SERVICE_ROLE_KEY` ห้ามใส่ใน `frontend/.env*`, ห้ามส่งไป Browser และห้าม commit ลง Git
- ถ้าไม่ตั้ง `PROFILE_STORAGE_BACKEND=supabase` ระบบจะใช้ Local Storage ต่อไป เหมาะเฉพาะการทดสอบบนเครื่อง
- รูปเก่าที่อยู่ใน `backend/runtime/uploads` ยังไม่ได้ย้ายอัตโนมัติ ต้องย้ายขึ้น Bucket แบบครั้งเดียวหรือให้ผู้ใช้ลงทะเบียนรูปใหม่ก่อนเปลี่ยน Production
- การสร้าง/ตั้งค่า Bucket ทำใน Supabase Dashboard หรือ SQL Editor ของโปรเจคจริง ไม่ได้ถูกรันโดยโค้ดนี้

ติดตั้งและรัน Backend บน Windows PowerShell:

```powershell
cd backend
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python -m uvicorn main:app --reload
```

ตรวจสอบว่า Backend ทำงาน:

```powershell
Invoke-RestMethod http://127.0.0.1:8000/
```

เปิดเอกสาร API ได้ที่ [http://127.0.0.1:8000/docs](http://127.0.0.1:8000/docs)

> ถ้าใช้ Backend บน Hugging Face ให้เปลี่ยน URL ในคำสั่งทดสอบเป็น `https://<space-name>.hf.space` และตรวจสอบว่า Deployment ได้รับ source code ล่าสุดแล้ว

### 2. อัปเดตโครงสร้าง Supabase

สำหรับฐานข้อมูลว่าง ให้เริ่ม Backend ตามข้อ 1 หนึ่งครั้งเพื่อสร้างตารางพื้นฐาน แล้วรัน SQL migrations ใน Supabase SQL Editor ตามลำดับ สำหรับฐานข้อมูลเดิม ให้รันเฉพาะรายการที่ยังไม่ได้ใช้

1. `backend/migrations/001_usage_violations.sql`
2. `backend/migrations/002_session_device_identity.sql`
3. `backend/migrations/003_agent_session_hardening.sql`
4. `backend/migrations/004_agent_delivery_reliability.sql`
5. `backend/migrations/005_point_system.sql`
6. `backend/migrations/006_agent_policy_hardening.sql`
7. `backend/migrations/007_point_requests.sql`
8. `backend/migrations/008_point_policy.sql`
9. `backend/migrations/009_remove_booking_point_requirement.sql`
10. `backend/migrations/010_database_cleanup.sql`
11. `backend/migrations/011_lab_device_registration.sql`
12. `backend/migrations/012_timezone_consistency.sql`
13. `backend/migrations/013_website_domain_policy.sql`
14. `backend/migrations/014_registration_otp_security.sql`
15. `backend/migrations/015_password_reset_otp.sql`
16. `backend/migrations/016_otp_ip_rate_limit.sql`
17. `backend/migrations/017_gatekeeper_scan_logs.sql`
18. `backend/migrations/018_ticket_replies.sql`
19. `backend/migrations/019_ticket_reply_status.sql`
20. `backend/migrations/020_schema_integrity_alignment.sql`
21. `backend/migrations/021_agent_maintenance_control.sql`

ก่อน Migration 020 ให้รัน `scripts/audit_database_readonly.py` เพื่อตรวจจำนวนแถวที่ยังขัดกับ constraints; Migration นี้จะหยุดก่อนแก้ schema หากพบข้อมูลที่ต้องจัดการ และจะไม่ลบหรือแก้ข้อมูลเดิมให้อัตโนมัติ

Migration ชุดนี้เพิ่มตาราง violation, device identity, session lifecycle, ระบบแต้มและ policy, OTP, Gatekeeper scan history และ ticket replies พร้อมปรับคีย์และ constraints ให้ตรงกับ Backend ส่วน Migration 021 เพิ่มสถานะและเวลาพัก Agent ชั่วคราวใน `lab_devices` การใช้ `Base.metadata.create_all()` ไม่สามารถปรับ schema ของตารางเดิมได้ จึงต้องรัน SQL migrations แยก

### 2.1 รัน Seed เพื่อสร้างข้อมูลเริ่มต้น

หลังรัน SQL migrations ครบแล้ว ให้ตรวจว่า `SQLALCHEMY_DATABASE_URL` ใน `backend/.env` ชี้ไปยังฐานข้อมูลที่ต้องการตั้งค่า หากยังไม่มีบัญชี `admin@smartlab.com` ให้ตั้ง `SEED_ADMIN_PASSWORD` ตามนโยบายรหัสผ่านของระบบ แล้วรันจากโฟลเดอร์หลักของโปรเจคใน PowerShell

```powershell
cd backend
.\.venv\Scripts\python.exe seed.py
```

เมื่อแสดง `Seed complete.` จะมี Role, ห้อง Lab, รายการโปรแกรมต้องห้าม และบัญชี Admin เริ่มต้นครบตามที่ Seed กำหนด บัญชี Admin ที่มีอยู่แล้วจะใช้รหัสผ่านเดิม หากอีเมลนี้มีบัญชีอยู่แต่ยังไม่มีสิทธิ์ Admin สคริปต์จะหยุดเพื่อให้ผู้ดูแลตรวจสอบบัญชี

### 3. รัน Frontend

คัดลอก [frontend/.env.example](frontend/.env.example) เป็น `frontend/.env.local` แล้วตั้ง URL ของ Backend ที่ต้องการเชื่อมต่อ

```env
VITE_API_URL=http://127.0.0.1:8000
```

จากนั้น:

```powershell
cd frontend
npm ci
npm run dev
```

## ทดสอบ AI Gatekeeper

Gatekeeper ต้องใช้กล้องและ model files ที่อยู่ใน `gatekeeper/Silent-Face-Anti-Spoofing/resources/`

```powershell
cd gatekeeper
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python smart_gatekeeper.py
```

Gatekeeper ใช้ ONNX Runtime บน CPU กับโมเดล Silent-Face MiniFASNetV2 แบบ FP32 เดิม ไฟล์ `.onnx` และ `.json` ต้องอยู่คู่กันในโฟลเดอร์โมเดล ไม่ต้องติดตั้ง PyTorch สำหรับการใช้งานปกติ หากต้อง build executable ให้ติดตั้ง requirements-build.txt แล้วรัน pyinstaller --noconfirm smart_gatekeeper.spec ดูการแปลงโมเดล การเทียบผลกับ PyTorch และผลวัดใน [ONNX FP32](docs/GATEKEEPER_ONNX.md)

เปิด Gatekeeper แล้วลงทะเบียนกล้องด้วยบัญชี Admin และเลือก Lab หากต้องกำหนด Backend เริ่มต้นสำหรับหน้าลงทะเบียน:

```powershell
$env:SMART_LAB_API_URL = "http://127.0.0.1:8000"
```

ผลที่คาดหวัง:

1. เปิดโปรแกรมแล้วสถานะเปลี่ยนเป็น `READY TO SCAN`
2. ใบหน้าจริงที่ผ่าน Liveness จะเข้าสู่ขั้นตอน `VERIFYING ACCESS...` และเรียก Backend เพื่อยืนยัน User และตรวจสิทธิ์
3. รูปถ่าย/หน้าจอควรได้ผล `ACCESS DENIED` แต่ผลขึ้นกับแสง กล้อง และคุณภาพภาพ
4. เปิดรูปแบบทดสอบหลายคนพร้อมกัน ควรแจ้งให้เข้าทีละคน
5. ถ้าไม่พบ User, Guest ยังไม่อนุมัติ, มี Ban หรือไม่มี Booking ที่ใช้งานได้ใน Lab นั้น ต้องได้ผล `ACCESS DENIED`
6. ถ้า model โหลดไม่ได้ ให้ตรวจไฟล์ ONNX/manifest, ONNX Runtime และกล้องก่อน ระบบจะไม่อนุญาตโดยข้าม Liveness หรือสลับ runtime อัตโนมัติ

การทดสอบปุ่ม Force ต้องเปิด DEV MOCK ก่อน และเป็นเพียงการตรวจสถานะหน้าจอ ไม่ใช่การทดสอบการเขียน Database

### ทดสอบ API ยืนยันตัวตนของ Gatekeeper

Endpoint รับภาพจากกล้องที่ลงทะเบียน ใช้ DeepFace/Facenet เปรียบเทียบกับ Embedding ใน `users` ตรวจสิทธิ์ และบันทึกประวัติ โดยไม่สร้าง Lab Session:

```powershell
$api = "http://127.0.0.1:8000"
curl.exe -X POST "$api/gatekeeper/identify" `
  -F "device_id=<registered-camera-id>" `
  -F "device_token=<registered-camera-token>" `
  -F "liveness_score=0.95" `
  -F "liveness_passed=true" `
  -F "face_image=@C:\path\to\camera-frame.jpg"
```

ผลสำเร็จคืน `access_granted: true`, `scan_id`, `booking_id`, `user_id`, `user_name` และคะแนนตรวจใบหน้า การสร้าง `lab_access_logs` ของเครื่องยังเกิดจาก Agent ตอนเริ่ม Session ประวัติกล้องอ่านผ่าน `GET /admin/gatekeeper/scans`

### API เดิมสำหรับทดสอบย้อนหลัง

`POST /gatekeeper/scan` ตอบ HTTP 410 และไม่เขียนข้อมูล การส่งเพียง email กับ `is_real` ไม่สามารถอนุญาตเข้าห้องได้ ให้ใช้ `/gatekeeper/identify` ตาม flow ด้านบน

## ทดสอบ Smart Lab Agent

Agent รุ่น source อยู่ที่ `smart-lab-agent/agent.pyw` ส่วนไฟล์ executable ที่ build แล้วอาจถูกเก็บแยก เพราะโฟลเดอร์ `dist/` ถูก ignore โดย Git

### ลงทะเบียนเครื่องกับ Lab ก่อนใช้งาน

Agent ต้องลงทะเบียนเครื่องและเลือก Lab ก่อนสร้าง Session ให้เปิด **Register This Computer**
จาก Start Menu หลังติดตั้ง MSI หรือเปิด wizard จาก source:

```powershell
cd smart-lab-agent
py -3.11 lab_setup.py
```

กรอก Backend URL, Admin email และ password แล้วกดโหลดรายชื่อ Lab เพื่อเลือก Lab ที่มีสถานะ
`active` การลงทะเบียนใช้ Admin session โดยตรง ไม่ต้องสร้างหรือคัดลอกรหัสจากหน้าเว็บ
รหัสผ่านและ Access Token ไม่ถูกบันทึกลงเครื่อง ส่วน Device Token จะถูกบันทึกไว้ที่
`%LOCALAPPDATA%\SmartLabAgent\device_registration.json` จากนั้นให้ปิดแล้วเปิด Agent ใหม่
ก่อนเริ่มใช้งาน Backend ที่ deploy ต้องมี endpoint `POST /admin/lab-devices/register`
รองรับก่อนลงทะเบียนด้วย wizard เวอร์ชันนี้

โปรแกรมใช้ PyQt6 ที่มีอยู่ใน Agent และมีโหมดหน้าจอคำสั่งสำรองกรณีเครื่องยังไม่มี PyQt6:

```powershell
py -3.11 lab_setup.py `
  --api-url http://127.0.0.1:8000 `
  --cli
```

### รันจาก source เพื่อดู log

```powershell
cd smart-lab-agent
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python agent.pyw
```

ค่าหลักใน `agent.pyw`:

- `API_URL`: URL ของ Backend ที่ Agent จะเรียก
- `SMART_LAB_API_URL`: override URL ของ Backend โดยไม่ต้องแก้ source
- `SMART_LAB_CODE`: คงไว้เป็นข้อมูล compatibility สำหรับ Agent รุ่นเดิม แต่ Backend ปัจจุบันกำหนด Lab จากเครื่องที่ลงทะเบียนเท่านั้น
- Backend บังคับการลงทะเบียนเครื่องเสมอ; ไม่รองรับการปิดข้อกำหนดผ่าน `SMART_LAB_REQUIRE_DEVICE_REGISTRATION=0`
- `SMART_LAB_AGENT_DEBUG=1`: ป้องกันการ logout Windows ระหว่างทดสอบ; ตั้งเป็น `0` ตอนใช้งานจริง
- `SMART_LAB_SESSION_CLEANUP`: ค่าเริ่มต้นคือเปิด (`1`) ตั้งเป็น `0` เฉพาะเมื่อต้องปิดชั่วคราวเพื่อแก้ปัญหา
- `SMART_LAB_AGENT_DATA_DIR`: โฟลเดอร์สำหรับ local SQLite outbox; ค่าเริ่มต้นคือ `%LOCALAPPDATA%\SmartLabAgent`
- `SMART_LAB_POLICY_REFRESH_SECONDS`: ความถี่ refresh policy; ค่าเริ่มต้น 60 วินาที
- `DEVICE_NAME` และ `DEVICE_MAC`: อ่านจากเครื่องและส่งตอนสร้าง session

เมื่อใช้งานจริง Backend จะใช้ `device_id` ที่ลงทะเบียนไว้เป็นแหล่งข้อมูลว่าเครื่องอยู่ Lab ใด
ไม่เชื่อ `lab_code` ที่ผู้ใช้แก้จาก Environment เพียงอย่างเดียว หากยังไม่ได้ลงทะเบียน
Agent จะไม่อนุญาตให้ Login สร้าง Session

เมื่อจบ Session และเปิดใช้ Session Cleanup ระบบจะขอปิดโปรแกรมของ Windows user เดิมก่อน
แล้วบังคับปิดเฉพาะโปรแกรมที่ยังค้างหลังรอ 10 วินาที โดยคง Agent และ Windows shell ไว้
จากนั้นล้าง cookies, history, saved login และ cache ของ Chrome/Edge/Brave/Vivaldi/Opera/Firefox
แต่เก็บ Bookmark และ Extension ไว้ และลบเฉพาะไฟล์ใหม่ที่ถูกสร้างใน Downloads ระหว่าง Session
ข้อมูลใน Backend และรายการใน local outbox ที่ยังรอส่งจะไม่ถูกลบ

ฟีเจอร์นี้อาจทำให้ข้อมูลที่ยังไม่ได้บันทึกในโปรแกรมอื่นหายได้ และ Browser Sync หรือ Windows
Credential Manager อาจทำให้ข้อมูลบางอย่างกลับมาได้ จึงควรทดสอบบนเครื่อง Lab ก่อนเปิดใช้จริง

ถ้าต้อง build executable ให้ติดตั้ง requirements-build.txt แล้วรัน pyinstaller --clean --noconfirm agent.spec

ถ้าทดสอบ Backend local ให้ตั้งค่า SMART_LAB_API_URL เป็น http://127.0.0.1:8000 ก่อนรัน Agent หรือ build executable ใหม่หลังแก้ค่าแล้ว

### Test case: บันทึกการใช้โปรแกรมปกติ

1. ใช้ Admin ตรวจว่ามี Lab และบัญชีผู้ใช้สำหรับทดสอบอยู่ใน Database
2. ถ้ายังไม่มีผู้ใช้ทดสอบ ให้สมัครบัญชี Student/Guest ผ่านหน้า Register แล้วให้ Admin อนุมัติ Guest ตาม flow ของระบบ
3. เปิด Agent และ login ด้วยบัญชีผู้ใช้ที่เตรียมไว้
4. เปิดโปรแกรมที่ไม่อยู่ใน blacklist เช่น Notepad หรือ Calculator อย่างน้อย 10 วินาที
5. เปลี่ยนไปยังโปรแกรมอื่นอย่างน้อย 10 วินาที
6. กดจบการใช้งานบน Agent
7. ตรวจ Database ตาม query ด้านล่าง

ข้อมูลที่ Agent ส่งตามปกติ:

- ตอน login: `POST /login`; Agent ใช้ access token ที่ได้ส่งเป็น Bearer token ตอนเริ่ม session และ Backend จะตรวจว่า email ตรงกับผู้ใช้ที่ login
- ตอนเริ่ม session: `POST /agent/start-session` ต้องส่ง Bearer token จากผู้ใช้ที่ login และ credential ของเครื่องที่ลงทะเบียน (`device_id`, `device_token`) พร้อม `client_session_id` ที่เก็บไว้จนกว่า Backend จะตอบสำเร็จ; Backend ใช้ผู้ใช้จาก token และปฏิเสธ email ที่ไม่ตรงกัน
- ตอนเริ่มและระหว่าง session: `GET /agent/policy` เพื่อโหลดกฎ Blacklist และ refresh ทุก 60 วินาที
- ระหว่างใช้งาน: `POST /agent/heartbeat` ทุก 30 วินาที โดย credential ต้องตรงกับเครื่องที่ผูกกับ session
- ระหว่างและหลัง session: `POST /agent/log-usage`, `POST /agent/log-violation` และ `POST /agent/end-session` ต้องมี credential ที่ตรงกับเครื่องซึ่งผูกกับ session; session เก่าที่ยังไม่ผูก device จะยอมรับเฉพาะเมื่อมีทั้ง Bearer token ของเจ้าของ sessionและ MAC/Lab ตรงกับเครื่องที่ลงทะเบียน แล้วจึงผูก device ให้ session
- Agent เก็บ usage และ violation ลง local SQLite outbox ก่อนส่ง โดยแต่ละ usage/violation มี `event_id`; ถ้าเน็ตหลุดจะ retry อัตโนมัติเมื่อ Heartbeat กลับมาสำเร็จ
- Agent ส่ง usage เป็น JSON list ที่มี `event_id`, `name`, `started_at`, `ended_at`, `duration`

ถ้าไม่มี Heartbeat เกิน 2 นาที Backend จะปิด Session เป็น `abandoned` ด้วย `end_reason = stale_cleanup` เมื่อมีการเริ่ม Session ใหม่

### Test case: ตรวจโปรแกรมผิดกฎ

1. เพิ่ม `notepad` ในหน้า Admin > Blacklist หรือในตาราง `blacklisted_apps`
2. เปิด Agent และเริ่ม session ใหม่
3. เปิด Notepad
4. Agent จะตรวจ Process ใหม่และ Active Window ทุกประมาณ 5 วินาที ควรแสดง violation dialog พร้อมจบ session
5. ตรวจว่ามีแถวใน `usage_violations`

ข้อมูล violation ที่ Agent ส่ง:

```text
POST /agent/log-violation
session_id, program_name, reason, action_taken,
process_name, exe_path, window_title, detection_source
```

กฎ Blacklist รองรับ `process_name`, `process_name_or_title`, `exe_path` และ `window_title` ผ่าน `match_type`/`match_value` ในตาราง `blacklisted_apps` ส่วน Backend จะตรวจซ้ำก่อนบันทึก violation เพื่อไม่รับรายการที่ไม่ตรงกับกฎที่เปิดใช้งานอยู่

## หน้า Admin คะแนนผู้ใช้

เปิดหน้า `/admin/points` จากเมนู `User Points` เพื่อดูคะแนนสะสม คะแนนรายวัน สถานะการจอง และสถานะ Ban ของผู้ใช้ทั้งหมด หน้าเว็บเรียก `GET /admin/points` ซึ่งอนุญาตเฉพาะบัญชีที่มี role `admin` และรองรับการค้นหา กรอง และเรียงลำดับข้อมูล

เมื่อคะแนนเหลือไม่เกินค่า `warning_threshold` (ค่าเริ่มต้น 20) ระบบจะแสดงคำเตือนให้ผู้ใช้ทราบ หากคะแนนเป็น 0 ผู้ใช้จะกด `ติดต่อ Admin เพื่อขอเพิ่มคะแนน` ได้หนึ่งคำขอที่ยังรอผลต่อครั้ง โดยจำนวนแต้มอิงจาก `point_request_amount` คำขอจะแสดงในหน้า `/admin/points` เพื่อให้ Admin อนุมัติหรือไม่อนุมัติ หากอนุมัติ ระบบจะบันทึกประวัติใน `point_logs` ด้วยเหตุผล `admin_grant` บัญชีที่คะแนนเป็น 0 จะไม่รับ Daily +1 อัตโนมัติ เพื่อไม่ให้ข้ามขั้นตอนคำขอกู้คะแนน

API ทดสอบคะแนนเปิดเฉพาะโหมด Development และต้องใช้บัญชี Admin

เปิดหน้า `/admin/points/policy` จากเมนู `Point Criteria` เพื่อปรับคะแนน Daily bonus, จบ Session, No-show, โปรแกรมต้องห้าม, ยกเลิกช้า, จำนวนแต้มที่คืนเมื่ออนุมัติคำขอ, เกณฑ์แจ้งเตือน และจำนวนวัน Ban แต่ละระดับ ค่าใหม่ถูกใช้กับเหตุการณ์และการตรวจสอบ Ban ครั้งถัดไป โดยไม่แก้ไขประวัติคะแนนเดิม ระบบจะบันทึกผู้แก้ไขและเวลาไว้ใน `point_policies` การจองห้องไม่มีเกณฑ์คะแนนขั้นต่ำแล้ว ผู้ใช้จะจองไม่ได้เฉพาะกรณีมี Ban ที่ยังไม่หมดอายุ

ถ้าคะแนนเข้าเงื่อนไข Ban หลายระดับ ระบบจะเลือกจำนวนวันของโทษที่สูงสุดเพียงรายการเดียว เช่น จากเดิม Ban 2 วันแล้วคะแนนลดลงเข้าเงื่อนไข Ban 5 วัน ระบบจะขยายวันสิ้นสุดเป็นโทษ 5 วันจากเวลาที่ตรวจพบ ไม่บวกเป็น 7 วัน และยังเก็บรายการเดิมไว้เป็นประวัติ

### Automated tests

รันจากโฟลเดอร์โปรเจค:

```powershell
cd backend
.\.venv\Scripts\python.exe -m unittest discover -s tests -p "test_*.py" -v

cd ..\frontend
npm test
```

GitHub Actions รัน lint, เทสต์ และ build ของ Frontend พร้อมเทสต์ Backend, Agent และ Gatekeeper ชุดทดสอบ Backend ใช้ SQLite และ PostgreSQL ที่สร้างชั่วคราวบน runner สำหรับ integration test ส่วนชุดทดสอบ Agent และ Gatekeeper รันบน Windows

## Query ตรวจผลใน Supabase

### ตรวจ session และ device identity

```sql
select
    l.id as session_id,
    l.user_id,
    l.lab_id,
    l.entry_time,
    l.exit_time,
    l.device_used,
    l.device_mac
from public.lab_access_logs l
order by l.id desc
limit 20;
```

### ตรวจการใช้โปรแกรมและเชื่อมกับ session

```sql
select
    p.id,
    p.lab_access_log_id as session_id,
    l.user_id,
    l.device_used,
    l.device_mac,
    p.program_name,
    p.usage_start_time,
    p.usage_end_time,
    p.duration_seconds
from public.program_usage_logs p
join public.lab_access_logs l on l.id = p.lab_access_log_id
order by p.id desc
limit 50;
```

> `lab_access_logs` เป็นแหล่งข้อมูลหลักเพียงจุดเดียวของเครื่องในระดับ session ส่วน `program_usage_logs` อ้างอิง session ผ่าน `lab_access_log_id` และรายงานต้อง JOIN ไปยัง session เมื่อต้องการชื่อหรือ MAC ของเครื่อง

### ตรวจ violation

```sql
select
    v.id,
    v.lab_access_log_id as session_id,
    l.user_id,
    v.program_name,
    v.reason,
    v.action_taken,
    v.detected_at
from public.usage_violations v
join public.lab_access_logs l on l.id = v.lab_access_log_id
order by v.id desc
limit 50;
```

## เกณฑ์ผ่านสำหรับการส่งต่องาน

- Backend เปิดได้และ `/docs` แสดง route ของ Agent และ Gatekeeper
- Supabase มี `usage_violations` และ `lab_access_logs.device_mac`
- Agent สร้าง session ที่มี `user_id`, `device_used`, `device_mac`
- Session ปกติจบด้วย `session_status = completed` และมี `end_reason`
- Session ที่ Agent หยุดส่ง Heartbeat ถูกปิดเป็น `abandoned`
- Agent บันทึกโปรแกรมอย่างน้อย 1 รายการและเชื่อมด้วย `lab_access_log_id`
- Agent ไม่ทำ usage/violation หายเมื่อ Backend หยุดตอบชั่วคราว และ retry เดิมได้โดยไม่สร้างแถวซ้ำ
- การเปิดโปรแกรมใน blacklist สร้าง violation และจบ session
- Gatekeeper โหลด model และแยก real face/spoof ได้ในสภาพแสงที่เหมาะสม
- การทดสอบ local ใช้ `DEBUG_MODE = True` เท่านั้น และห้ามนำ password, API key หรือ Database URL จริงใส่ใน README/Git

## ตรวจสอบก่อนส่งงาน

```powershell
git status --short
git diff --check
cd frontend
npm run lint
npm run build
```

หลัง push เข้า `main` งาน Sync Backend ไป Hugging Face จะเริ่มเมื่อ CI ทั้งสี่ส่วนผ่าน ตรวจสถานะใน GitHub Actions แล้วเรียก `/openapi.json` หลัง deploy เพื่อยืนยันว่า Space ใช้ Backend ล่าสุด

## โครงสร้างสำคัญ

ดู [คู่มือจัดวางไฟล์และผลลัพธ์ build](docs/PROJECT_STRUCTURE.md) สำหรับหน้าที่ของแต่ละโฟลเดอร์และข้อควรระวังก่อนย้ายหรือลบไฟล์
ดู [Tech Stack](docs/TECH_STACK.md) สำหรับเทคโนโลยี, dependency manifests และภาพการเชื่อมต่อของแต่ละระบบ

```text
docs/                       # คู่มือโครงสร้างและเทคโนโลยีโปรเจค
scripts/                    # เครื่องมือตรวจสอบข้ามระบบ
tests/fixtures/             # ข้อมูลทดสอบร่วมของ Frontend / Backend / Agent
build/                      # release snapshot และ QA output ในเครื่อง (ไม่ commit)
output/                     # benchmark/acceptance evidence ที่เอกสารอ้างอิง

backend/
  main.py, models.py, database.py
  routers/                 # API endpoints
  migrations/              # SQL migrations (เรียงตามเลข)
  tests/                   # Backend tests
  runtime/                 # ไฟล์ runtime ในเครื่อง เช่น uploads (ไม่ commit)

frontend/
  src/
    components/             # UI components ที่ใช้ซ้ำ
    context/                # React contexts
    pages/                  # หน้าของแอป
    utils/                  # Utilities
  public/                   # Static assets
  tests/                    # Frontend tests
  dist/                     # Vite build output (สร้างใหม่ได้, ไม่ commit)
  node_modules/             # Dependencies (ติดตั้งใหม่ได้, ไม่ commit)

smart-lab-agent/
  agent.pyw                 # Agent entry point
  installer/                # MSI build script, template และคู่มือ
  tests/                    # Agent tests
  build_msi/<build-id>/     # ไฟล์ระหว่าง build (ไม่ commit)
  build_msi/qa-archive/     # โฟลเดอร์ QA เบราว์เซอร์เก่า (ไม่ commit)
  dist_msi/<build-id>/      # MSI/EXE ในเครื่องสำหรับแจกจ่าย (ไม่ commit)
  dist_msi/archive/         # MSI รุ่นก่อนหน้าในเครื่อง (ไม่ commit)

gatekeeper/
  smart_gatekeeper.py
  device_registration.py
  tests/                    # Gatekeeper tests
  Silent-Face-Anti-Spoofing/ # Vendored anti-spoofing code และ model files
  runtime/                  # Runtime data (ไม่ commit)
  known_faces/              # Face data ในเครื่อง (ไม่ commit)
  build_msi/<build-id>/     # ไฟล์ระหว่าง build (ไม่ commit)
  dist_msi/<build-id>/      # ตัวติดตั้งที่ build ในเครื่อง (ไม่ commit)

# Local-only environments / generated data
backend/venv/  gatekeeper/venv/  smart-lab-agent/venv/
```

โฟลเดอร์ `runtime/`, `known_faces/`, `venv/`, `node_modules/`, `dist/`, `build/`, `build_msi/` และ `dist_msi/` เป็นข้อมูลเฉพาะเครื่องหรือผลลัพธ์ที่สร้างใหม่ได้ ไฟล์ MSI และ EXE อยู่ใน `.gitignore` ดู [คู่มือโครงสร้างโปรเจค](docs/PROJECT_STRUCTURE.md) ก่อนย้ายไฟล์ build เพราะ installer บางรุ่นอ้างอิง path เดิม

ดาวน์โหลดตัวติดตั้ง MSI ได้จาก [GitHub Releases](https://github.com/Chonlasit-junn/smart-lab-system/releases) ดูรายละเอียดการเปลี่ยนแปลงใน [CHANGELOG](CHANGELOG.md) และขอบเขตสิทธิ์ของโค้ดใน [LICENSE](LICENSE)

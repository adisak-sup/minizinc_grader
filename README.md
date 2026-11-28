# MiniZinc Grader

ระบบตรวจการบ้าน MiniZinc ของวิชา Selected Topics in CPE (2/2569) — ออกแบบตาม [DESIGN.md](DESIGN.md) (MVP = Phase 1)

## โครงสร้าง
| path | หน้าที่ |
|---|---|
| `core/models.py` | User (whitelist), Week, RunProfile, Problem, TestCase, Submission, TestResult, Extension, AuditLog |
| `core/judge/` | `command.py` สร้าง argv จาก RunProfile · `sandbox.py` รัน container ทิ้งครั้งเดียว · `dzn.py` แปลงคำตอบ JSON → .dzn · `pipeline.py` ตรวจ + ให้คะแนน |
| `core/management/commands/` | `worker` (คิว SKIP LOCKED) · `import_problems` · `import_users` · `create_totp` · `deploy_check` |
| `runner/` | image sandbox: MiniZinc 2.11.0 bundle (ตรวจ sha256 ตอน build) |
| `compose.yaml`, `Caddyfile` | Caddy (HTTPS) + web + worker × 2 + PostgreSQL |
| `deploy/` | `bootstrap.sh` เตรียมเครื่อง · `deploy.sh` deploy/rollback/freeze · `backup.sh` pg_dump รายวัน |
| `tools/` | `push_problems.sh` นำเข้าโจทย์จาก repo วิชา · `ship_local_build.sh` build บน server แล้ว deploy |

## พัฒนาบนเครื่องตัวเอง
```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
DJANGO_DEBUG=1 .venv/bin/python manage.py test core          # ต้องมี minizinc ใน PATH สำหรับ test การตรวจ
DJANGO_DEBUG=1 JUDGE_BACKEND=local .venv/bin/python manage.py migrate
```
`JUDGE_BACKEND=local` รัน minizinc ของเครื่องโดยตรง (ไม่มี sandbox) ใช้ได้เฉพาะตอน `DJANGO_DEBUG=1`

## งานประจำ (บน server ผ่าน `ssh grader`)
ตั้ง alias ก่อน: `alias dc='docker compose --env-file .env --env-file .deploy.env'` แล้ว `cd /srv/grader`

- **นำเข้าโจทย์** (จากเครื่องอาจารย์): `tools/push_problems.sh ../69_2/week01/workshop` → โจทย์ใหม่เป็น draft
  แล้วตั้ง `due_at` + publish ในหน้า Admin → Problems (action "ลองรันเฉลย" ใช้ตรวจว่าเฉลยได้เต็ม)
- **นำเข้ารายชื่อ**: Admin → Import รายชื่อ (CSV `email,student_id,full_name,section[,role]`) → ได้ไฟล์ `initial-passwords-*.csv` (ดาวน์โหลดได้ครั้งเดียว) สำหรับแจกนิสิต
- **ลืมรหัสผ่าน**: Admin → Users → เลือกคน → action "รีเซ็ตรหัสผ่าน"
- **Export คะแนน**: Admin → Export คะแนน (CSV, เปิดใน Excel ได้ภาษาไทยถูก)
- **Rejudge**: Admin → Problems/Submissions → action "Rejudge"
- **Backup**: cron ทุกวัน 03:30 → `/srv/grader/backups/` (เก็บ 14 วัน) — copy ออกนอกเครื่องเป็นระยะ:
  `scp grader:/srv/grader/backups/*.sql.gz ~/grader-backups/`
- **Deploy อัตโนมัติ**: push เข้า `main` → GitHub Actions: test → build image ขึ้น GHCR → สั่ง `deploy.sh <sha>` บน server ผ่าน SSM
  (role `github-deploy-minizinc-grader` ทำได้แค่สั่งเครื่องนี้, ไม่มี key ใน GitHub)
  - ถูกยกเลิกอัตโนมัติถ้ามี deadline ภายใน 6 ชม. หรือมีงานในคิว → ถ้าจำเป็นจริง: Actions → ci → Run workflow → ติ๊ก force
  - deploy มือแบบ build บน server (สำรอง): `tools/ship_local_build.sh`
- **บัญชี admin แรก**: `ssh -t grader 'cd /srv/grader && docker compose --env-file .env --env-file .deploy.env exec web python manage.py createsuperuser'`
  → login ที่หน้าแรก → เมนู 2FA ตั้งแอป authenticator → เข้า `/admin/login/` ด้วยรหัสผ่าน + รหัส 6 หลัก

## ความลับ
`.env` อยู่บน server เท่านั้น (`/srv/grader/.env`, chmod 600) — ดู `.env.example` สำหรับรายการตัวแปร
ห้ามใส่เฉลย/checker/hidden test ใน repo นี้ — อยู่ใน repo วิชา (private) และในฐานข้อมูลเท่านั้น

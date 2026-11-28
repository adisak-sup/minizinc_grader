# MiniZinc Autograder — เอกสารออกแบบ (v0.1)

สำหรับวิชา Selected Topics in CPE: MiniZinc ภาค 2/2569 (เริ่ม 1 ธ.ค. 69)
อ้างอิงรูปแบบการบ้านจริง: `69_2/week01/workshop/HOMEWORK01.md`, checker `ws01b_wifi.mzc.mzn`

---

## 0. สรุปการตัดสินใจหลัก

| เรื่อง | ข้อเสนอ |
|---|---|
| ภาษา/เฟรมเวิร์ก | Python + **Django** (มี admin, ORM, auth, CSRF ในตัว ลดงานหน้า admin มาก) |
| Login | รหัสนิสิต/อีเมล + รหัสผ่าน — admin สร้างบัญชีและออกรหัสเริ่มต้น นิสิตต้องเปลี่ยนเองตอน login ครั้งแรก (เปลี่ยนจาก Google Sign-In เมื่อ 28 พ.ย. 69) |
| ฐานข้อมูล | PostgreSQL |
| คิวงานตรวจ | คิวในฐานข้อมูล (PostgreSQL `SELECT … FOR UPDATE SKIP LOCKED`) + worker แยก process — นิสิต ≤ 20 คน ไม่ต้องใช้ Redis |
| การรันโค้ดนิสิต | Docker container ใช้ครั้งเดียวทิ้ง ไม่มี network, จำกัด CPU/RAM/เวลา |
| เวอร์ชัน MiniZinc | **2.11** ตรึงทั้งเทอม (ตรงกับที่ให้นิสิตติดตั้ง) แสดงบนหน้าเว็บ |
| คำสั่ง MiniZinc | ตั้ง solver + option ได้ต่อโจทย์ (และต่อ test case) จาก allowlist; แสดงคำสั่งเดียวกันให้นิสิตรันเองได้ (ข้อ 4A) |
| Deploy | repo ใต้บัญชี GitHub ส่วนตัว · GitHub Actions → build image → GHCR → deploy อัตโนมัติ (ข้อ 8A) |
| วิธีอ่านคำตอบนิสิต | `--output-mode json` → ไม่ใช้ส่วน `output` ของนิสิต แปลงเป็น `.dzn` เองแล้วส่งให้ checker |
| checker | ใช้ `.mzc.mzn` แบบที่ทำอยู่แล้ว (พิมพ์ `[check] ... PASS/FAIL` + `SCORE: x/y`) และรองรับ Python checker สำหรับโจทย์ซับซ้อน |
| การนับคะแนน | นับ submission ที่ดีที่สุดต่อโจทย์ (ตามกติกาการบ้าน) |
| เครื่อง | AWS EC2 **t3.small** (2 vCPU / 2 GB) Sydney `ap-southeast-2` บน Free plan (เครดิต $100, 182 วัน) + docker compose (Caddy, web, postgres, worker × 2) — ข้อ 8B |

---

## 1. บทบาทผู้ใช้ (Roles)

| Role | สิทธิ์ |
|---|---|
| **Student** | ดูโจทย์ที่เปิด, ส่งงาน, ดู submission/ผลตรวจ/คะแนนของตัวเองเท่านั้น |
| **TA** | ดู submission ทุกคน, rejudge, ดูคิว, ตอบคำถาม — แก้โจทย์/คะแนนไม่ได้ (หรือเปิดสิทธิ์แยกได้) |
| **Admin** (อาจารย์) | ทุกอย่าง: user, โจทย์, test data, deadline, override คะแนน, export |

> เพิ่ม role TA ตั้งแต่แรก ถึงตอนนี้ยังไม่มี TA ก็ตาม เพราะแก้ทีหลังยากกว่า

---

## 2. การยืนยันตัวตน (รหัสผ่าน)

### 2.1 ขั้นตอน
1. admin import รายชื่อ (CSV: `email,student_id,full_name,section[,role]`) หรือเพิ่มทีละคน → ระบบสุ่มรหัสผ่านเริ่มต้น 10 ตัว (ไม่มีตัวที่สับสน 0/O/1/l) แล้วให้ดาวน์โหลดเป็น CSV **ครั้งเดียว** — ในฐานข้อมูลเก็บแค่ hash
2. นิสิต login ด้วย **รหัสนิสิตหรืออีเมล** + รหัสผ่าน
3. รหัสที่ admin ออกให้ (`must_change_password`) → ระบบบังคับไปหน้าเปลี่ยนรหัสก่อนใช้งานอื่น
4. นิสิตเปลี่ยนรหัสเองได้ตลอดที่เมนู "เปลี่ยนรหัสผ่าน" (อย่างน้อย 10 ตัว, ไม่ใช่รหัสยอดนิยม)
5. ลืมรหัส: admin ใช้ action "รีเซ็ตรหัสผ่าน" → ได้รหัสใหม่ (CSV) → นิสิตต้องเปลี่ยนอีกครั้ง

### 2.2 ข้อควรทำ
- hash ด้วย PBKDF2 ของ Django; ไม่เก็บหรือ log รหัสผ่านแบบอ่านได้
- จำกัดการลองผิด: 8 ครั้งต่อบัญชี / 40 ครั้งต่อ IP ภายใน 15 นาที → ล็อกชั่วคราว; บันทึก `login_failed` ใน audit log
- **admin/TA ต้องใช้ 2FA (TOTP)** สำหรับหน้า `/admin/`: ตั้งที่ `/account/2fa/` (พิมพ์ key ลงแอป authenticator) แล้วเข้าที่ `/admin/login/` ด้วยรหัสผ่าน + รหัส 6 หลัก
- แจกรหัสเริ่มต้นแบบรายคน (เช่น พิมพ์แจกในห้อง) ไม่ส่งไฟล์ทั้งชุดในกลุ่มแชท; ลบไฟล์ CSV หลังแจก
- ถ้าภายหลังอยากใช้ Google หรือ KU ALL-Login เพิ่มเป็น authentication backend อีกตัวได้ โดยไม่แตะส่วนอื่น

---

## 3. โครงสร้างข้อมูล (Data Model)

```
Term (ภาคเรียน) ─┬─ Week ── Problem ─┬─ TestCase
                 │                    ├─ ProblemFile (starter, รูป, ไฟล์แจก)
                 │                    └─ Checker
                 └─ Enrollment ── User
User ── Submission ── TestResult (1 แถวต่อ test case)
```

| ตาราง | ฟิลด์สำคัญ |
|---|---|
| **User** | email (unique), student_id (unique), ชื่อ-สกุล, section, role, is_active, password (hash), must_change_password, last_login |
| **Term** | ชื่อ (2/2569), active — เผื่อใช้ซ้ำปีหน้า และ clone โจทย์ข้ามเทอม |
| **Week** | number, title, start_date, is_visible, default_run_profile |
| **RunProfile** | ชื่อ (เช่น `gecode-basic`, `cp-sat-30s`), solver, option ต่าง ๆ (ข้อ 4A), memory_limit — ใช้ซ้ำข้ามโจทย์ได้ |
| **Problem** | week, code (`ws01b`), title, statement (Markdown), type (ดูข้อ 4), required_filename, output_schema (ชื่อ/ชนิดตัวแปรที่ต้องมี), max_score, run_profile (ว่าง = ใช้ของสัปดาห์), open_at, due_at, close_at, late_policy, max_submissions, cooldown_sec, is_published, version |
| **TestCase** | problem, name, data_file (.dzn/.json), visibility (`public` / `hidden`), weight, run_override (เช่น เวลานานขึ้นสำหรับข้อมูลใหญ่), best_known_objective, objective_sense, ref_time, order |
| **Checker** | problem, kind (`mzc` / `python`), file, version |
| **Submission** | user, problem, problem_version, file (เก็บต้นฉบับ + sha256), submitted_at (เวลาเซิร์ฟเวอร์), ip, status, score, is_late, judged_at, judge_version |
| **TestResult** | submission, testcase, status, score, objective, solve_time, checker_output, stderr_excerpt |
| **Extension** | user, problem, new_due_at, reason (ขยายเวลารายคน เช่น ป่วย) |
| **ScoreOverride** | user, problem, score, reason, by_admin, at |
| **Announcement** | title, body, published_at |
| **AuditLog** | actor, action, target, before/after, ip, at |

**สถานะผลตรวจ (status) ต่อ test case:**
`QUEUED` · `RUNNING` · `PASS` · `PARTIAL` · `FAIL` (ผิดกฎ) · `UNSAT` · `NO_SOLUTION` (หมดเวลาไม่มีคำตอบ) · `TLE` · `MLE` · `COMPILE_ERROR` · `RUNTIME_ERROR` · `MISSING_VAR` (ไม่มีตัวแปรตามชื่อที่กำหนด) · `SYSTEM_ERROR` (ปัญหาฝั่งระบบ → ไม่นับคะแนน, แจ้ง admin, rejudge อัตโนมัติ)

---

## 4. ประเภทโจทย์และวิธีให้คะแนน

| type | ใช้กับ | ให้คะแนนอย่างไร |
|---|---|---|
| `satisfy` | หาคำตอบที่ถูกกฎ | checker ตรวจทุกกฎ ให้คะแนนตามกฎที่ผ่าน (แบบ 1A/1B) |
| `optimal` | ต้องได้ค่าที่ดีที่สุด (ข้อมูลเล็ก) | ถูกกฎ + objective = ค่า optimal ที่ทราบ |
| `quality` | optimization ที่รันนาน | ถูกกฎ + คะแนนตามความห่างจาก best-known (ข้อ 4.2) |
| `performance` | สัปดาห์ 10 "ทำโมเดลให้เร็ว ≥10 เท่า" | ถูกต้อง + คะแนนตามเวลาเทียบ reference (ข้อ 4.3) |

### 4.1 ขั้นตอนการตรวจ 1 test case (pipeline)

```
[1] Run    : minizinc <option จาก RunProfile ของโจทย์/test — ข้อ 4A>
             --output-mode json --json-stream [--intermediate-solutions] student.mzn test.dzn
             (ใน sandbox A — มีแค่ student.mzn + test.dzn)
[2] Parse  : อ่าน JSON stream → เอา "คำตอบสุดท้ายที่สมบูรณ์" (ถ้าโดน kill ก็ยังได้คำตอบล่าสุด)
             สถานะ solver: UNSAT / UNKNOWN / OPTIMAL / SATISFIED / ERROR
[3] Validate: ตรวจว่ามีตัวแปรครบตาม output_schema และชนิด/ขนาดถูก
             → สร้าง solution.dzn เอง (escape ทุกค่า ไม่ copy ข้อความดิบของนิสิต)
[4] Check  : minizinc checker.mzc.mzn test.dzn solution.dzn  (ใน sandbox B — ไม่มีโค้ดนิสิต)
             อ่านบรรทัด [check] และ SCORE / OBJECTIVE
[5] Score  : รวมคะแนนตาม weight ของ test case
```

จุดสำคัญ:
- **checker คำนวณ objective เองจากค่าตัวแปร** ไม่เชื่อค่า objective ที่โมเดลนิสิตรายงาน
- ใช้ `--output-mode json` ทำให้ส่วน `output` ของนิสิตไม่มีผลต่อการตรวจ (กันการพิมพ์ `SCORE: 10/10` ปลอม และกันปัญหาฟอร์แมต output)
- ยังเปิดให้ checker เป็น Python ได้ สำหรับโจทย์ที่เขียนเงื่อนไขใน MiniZinc ลำบาก (เช่น ตรวจ tour, schedule ซับซ้อน)

### 4.2 โจทย์ optimization แบบจำกัดเวลา (`quality`)

**การรัน**
- solver และ option มาจาก RunProfile ของโจทย์ (เช่น `--solver cp-sat -t 30000 -p 1 -r 42`) — นิสิตเลือกเองไม่ได้ เพื่อความยุติธรรม
- ระบบบังคับ `--intermediate-solutions` และ kill แบบ wall-clock ที่ T + grace (เผื่อเวลา flatten)
- ใช้คำตอบสุดท้ายที่ solver พิมพ์ก่อนหมดเวลา
- worker 1 ตัว = 1 core ไม่แชร์ เพื่อให้ผลแต่ละครั้งใกล้เคียงกัน

**สูตรคะแนน (ต่อ test case)** — admin ตั้งค่าได้ต่อโจทย์
```
ถ้าไม่ feasible                      → 0
gap = (obj − best) / max(|best|, 1)    (minimize)
gap = (best − obj) / max(|best|, 1)    (maximize)
score = weight × [ floor + (1 − floor) × max(0, 1 − gap / G) ]
```
- `floor` = คะแนนขั้นต่ำเมื่อคำตอบถูกกฎ (เช่น 0.3) — ให้รางวัลการโมเดลถูกแม้ยังไม่เก่ง
- `G` = gap ที่คะแนนส่วนคุณภาพเหลือ 0 (เช่น 0.20 = ห่าง 20%)
- ทางเลือก: ตารางขั้นบันได เช่น gap ≤ 0% = 100%, ≤ 2% = 90%, ≤ 5% = 75%, ≤ 10% = 60%, feasible = 30%
- ถ้านิสิต **ดีกว่า best-known** → ได้เต็ม + แจ้ง admin ให้พิจารณาอัปเดต best-known

**การหา best-known:** ตอน admin เพิ่ม test case ให้ระบบรันเฉลยด้วยเวลานาน (เช่น 10 นาที หรือ solver หลายตัว) แล้วบันทึกค่า + ระบุว่าเป็น proven optimal หรือไม่

**ความไม่แน่นอนของเวลา:** solver ที่มี seed/การแข่งเวลา อาจได้ผลต่างกันเล็กน้อยระหว่างรอบ → ตรึง seed, ใช้ 1 thread, แสดงเวลา/objective ทุกครั้ง และให้ admin rejudge ได้

### 4.3 โจทย์วัดความเร็ว (`performance`)
- เก็บ `ref_time` ของโมเดลต้นฉบับ (ที่ช้า) โดยรันบน worker เครื่องเดียวกัน
- รันโมเดลนิสิต 3 ครั้ง ใช้ค่า median
- คะแนน = ถูกต้อง (บังคับ) + ส่วนความเร็ว ตาม speedup = ref_time / student_time (เช่น ≥10× เต็ม, 5× ครึ่ง)
- วัด ref ใหม่เมื่อเปลี่ยนเครื่อง/เวอร์ชัน MiniZinc

### 4.4 โจทย์สัปดาห์ 11 (ห่อโมเดลด้วย Python)
ต้องรัน Python ของนิสิต = ความเสี่ยงสูงกว่ามาก → แนะนำ **ไม่รวมใน phase แรก** (ตรวจมือ หรือทำ sandbox แยกทีหลัง ใช้ image ที่มี `minizinc` Python package และข้อจำกัดเดียวกัน)

---

## 4A. การตั้งค่าคำสั่ง MiniZinc ต่อโจทย์ (RunProfile)

เป้าหมาย: แต่ละสัปดาห์/โจทย์ใช้ solver และ option **เดียวกับที่อาจารย์ใช้ตอน live demo** และนิสิตรันคำสั่งเดียวกันบนเครื่องตัวเองได้

### 4A.1 ลำดับการใช้ค่า
```
ค่าเริ่มต้นของระบบ → RunProfile ของสัปดาห์ → RunProfile ของโจทย์ → override ของ test case
```
เช่น สัปดาห์ 1–3 ใช้ `gecode` ทั้งสัปดาห์, สัปดาห์ 5 ข้อ job-shop ใช้ `cp-sat -t 30000`, test ข้อมูลใหญ่สุดให้ `-t 60000`

### 4A.2 option ที่ admin ตั้งได้ (แบบฟอร์ม ไม่ใช่ช่องพิมพ์คำสั่งอิสระ)

| ฟิลด์ | option ที่สร้าง | ตรวจค่า |
|---|---|---|
| solver | `--solver <id>` | ต้องเป็น solver ที่ติดตั้งใน image จริง (worker รายงานจาก `minizinc --solvers-json`) |
| เวลาจำกัด | `--time-limit <ms>` | 1 วินาที – 10 นาที |
| จำนวน thread | `-p <n>` | 1–จำนวน core ของ worker (ค่าเริ่มต้น 1) |
| random seed | `-r <n>` | ตัวเลข |
| free search | `-f` | เปิด/ปิด (เฉพาะ solver ที่รองรับ) |
| ระดับ optimisation ตอน compile | `-O0` … `-O5` | ค่าในช่วงนั้น |
| ทุกคำตอบ / n คำตอบ | `-a` / `-n <k>` | สำหรับโจทย์ "หาคำตอบทั้งหมด" → checker ได้รายการคำตอบ (ใช้ Python checker) |
| คำตอบระหว่างทาง | `--intermediate-solutions` | บังคับเปิดอัตโนมัติสำหรับโจทย์ `quality` |
| statistics | `--statistics` | เปิด/ปิด — แสดงจำนวน node/failures/เวลาให้นิสิตดู (เหมาะกับสัปดาห์ที่สอนเรื่อง search/ความเร็ว) |
| option อื่นของ solver | เลือกจาก allowlist (ตาราง `AllowedOption`: ชื่อ, ชนิดค่า, ช่วงค่า) | admin เพิ่มรายการใน allowlist ได้ แต่ทุกค่าต้องผ่านการตรวจชนิด |
| memory / grace | (ข้อจำกัดของ container) | ตามค่าเครื่อง |

### 4A.3 กฎความปลอดภัยของคำสั่ง
- สร้างคำสั่งเป็น **argv list** แล้วเรียกตรง ๆ ไม่ผ่าน shell (ไม่มี string concatenation)
- **ห้าม option ที่เกี่ยวกับไฟล์/path** เช่น `-I`/`--search-dir`, `--stdlib-dir`, `-o`/`--output-to-file`, `--fzn`, `--ozn`, `--keep-files`, `--param-file`, `--solver` ที่เป็น path ของ `.msc`
- option ที่ระบบคุมเอง (แก้ไม่ได้): `--output-mode json`, `--json-stream`, ชื่อไฟล์ model/data
- ถึงตั้งค่าผิด ก็ยังรันอยู่ใน sandbox (ข้อ 9.1) อยู่ดี — allowlist คือชั้นป้องกันแรก ไม่ใช่ชั้นเดียว

### 4A.4 สิ่งที่นิสิตเห็น
หน้าโจทย์แสดงกล่อง "คำสั่งที่ใช้ตรวจ" พร้อมปุ่ม copy เช่น
```bash
# MiniZinc 2.11.x
minizinc --solver cp-sat --time-limit 30000 -p 1 -r 42 ws05_jobshop.mzn data/public1.dzn
```
(ไม่แสดง option ภายในอย่าง `--output-mode json`) — ถ้าคำสั่งต่างกันต่อ test case แสดงแยกแต่ละ test

### 4A.5 เครื่องมือของ admin
- ปุ่ม **"ลองรัน"**: รันเฉลยกับ RunProfile ที่กำลังแก้ ดูเวลา/objective ก่อนบันทึก (ช่วยเลือกเวลาจำกัดที่เหมาะ)
- เปลี่ยน RunProfile หลังมีคนส่งแล้ว → ระบบถามว่าจะ rejudge ไหม
- เพิ่ม solver ใหม่ = แก้ Dockerfile ใน repo → CI build image ใหม่ (ข้อ 8A) → solver โผล่ในรายการให้เลือกอัตโนมัติ
- repo **ไม่เก็บไฟล์ solver** — เก็บแค่ Dockerfile (สูตร ไม่กี่บรรทัด) ที่ดาวน์โหลด MiniZinc จาก GitHub Releases ตอน build; image ที่ได้ไปอยู่ใน GHCR ไม่ใช่ใน repo
- ทำไมไม่ติดตั้ง MiniZinc บน server ตรง ๆ: โค้ดนิสิตต้องรันใน container (sandbox) จึงต้องมี MiniZinc อยู่ใน container อยู่ดี; การใส่ไว้ใน image ทำให้ เครื่องอาจารย์ / CI / server ใช้เวอร์ชันเดียวกันเป๊ะ, rollback ได้พร้อมโค้ด, ย้าย server ไม่ต้องติดตั้งใหม่ (ทางเลือก: ติดตั้งบน host ที่ `/opt/minizinc` แล้ว mount แบบ read-only เข้า container ก็ได้ แต่ต้องดูแลเวอร์ชันบนแต่ละเครื่องเอง)
- runner image ใช้ MiniZinc bundle สำหรับ Linux **เวอร์ชัน 2.11.x** (ตรึงเลข patch ใน Dockerfile, ตรวจ checksum ของไฟล์ที่ดาวน์โหลด) ซึ่งมี Gecode, Chuffed, OR-Tools CP-SAT, HiGHS, COIN-BC — CI รัน `minizinc --solvers-json` ตอน build เพื่อยืนยันรายการ solver จริง
- ขยับ patch (เช่น 2.11.1 → 2.11.2) ระหว่างเทอมได้เมื่อจำเป็น แต่ต้อง rejudge เฉลยทุกโจทย์ใน staging/local ก่อน และแจ้งนิสิต; ไม่ขยับ minor (2.12) ระหว่างเทอม

---

## 5. นโยบายการส่งและคะแนน

- **นับครั้งที่ดีที่สุด** ต่อโจทย์ (ตั้งเป็น `best` / `latest` ได้ต่อโจทย์)
- **ช่วงเวลา:** `open_at` → `due_at` (ตรงเวลา) → `close_at` (ปิดรับ) ช่วงระหว่าง due–close = ส่งช้า
- **นโยบายส่งช้า:** ไม่รับ / หัก x% ต่อวัน / คะแนนสูงสุดไม่เกิน y% — ตั้งต่อโจทย์
- **ขยายเวลารายคน** (Extension) บันทึกเหตุผล
- **จำกัดการส่ง:** cooldown (เช่น 1 ครั้ง/2 นาที) และ/หรือ จำนวนครั้งต่อวัน — กันการ "ส่งลองผิดลองถูก" เพื่อเดา hidden test และกันคิวแน่นก่อน deadline
- คิวงาน 1 คนรันได้ทีละ 1 submission
- **Rejudge:** เมื่อแก้ test/checker ระบบ rejudge ทุก submission ของโจทย์นั้น เก็บผลเดิมไว้ใน history (คะแนนเปลี่ยนต้องมีบันทึก)
- **Override:** admin แก้คะแนนรายคนได้ ต้องใส่เหตุผล (อยู่ใน audit log)
- **Freeze:** หลังปิดรับ คะแนนไม่เปลี่ยน ยกเว้น admin rejudge/override

---

## 6. หน้าผู้ใช้ (Student)

1. **Dashboard** — โจทย์แยกตามสัปดาห์, สถานะ (ยังไม่ส่ง / ได้ x/10), เวลาที่เหลือก่อน deadline, ประกาศล่าสุด
2. **หน้าโจทย์** — คำอธิบาย (Markdown + รูป), ดาวน์โหลด starter file และ public test data, ชื่อไฟล์ที่ต้องส่ง, เกณฑ์คะแนน, solver/เวลาที่ใช้ตรวจ, จำนวนครั้งที่ส่งได้
3. **ส่งงาน** — upload ไฟล์ `.mzn` หรือวางโค้ดในกล่อง (editor มี syntax highlight); ระบบตรวจเบื้องต้นทันที (ขนาด, UTF-8, ชื่อไฟล์)
4. **ประวัติ submission** — รายการทุกครั้ง: เวลา, สถานะ, คะแนน, ★ ครั้งที่นับคะแนน
5. **ผลตรวจรายครั้ง**
   - ดูโค้ดที่ส่งครั้งนั้น (ดาวน์โหลดได้)
   - ตาราง test case: สถานะ, คะแนน, เวลา, objective, gap (สำหรับ `quality`)
   - **public test:** แสดงข้อความ checker ครบ (`[check] ... PASS/FAIL`) และ compile error
   - **hidden test:** แสดงแค่สถานะ + คะแนน (ไม่แสดงข้อมูล, stdout, หรือข้อความที่อาจเปิดเผยข้อมูล)
   - ผลอัปเดตแบบ live (polling/SSE) ระหว่างรอคิว พร้อมลำดับในคิว
6. **คะแนนของฉัน** — ตารางทุกสัปดาห์, รวม, แสดงว่าคะแนนไหนโดนหักส่งช้า/ถูก override
7. (ทางเลือก) **Leaderboard แบบนิรนาม** สำหรับโจทย์ `quality` — แสดง objective ดีที่สุดของชั้น เพิ่มแรงจูงใจ ปิดได้

---

## 7. หน้า Admin

### 7.1 จัดการผู้ใช้
- เพิ่มทีละคน / **import CSV** จากรายชื่อลงทะเบียน (รหัสนิสิต, ชื่อ, หมู่เรียน)
- เปิด/ปิดสิทธิ์, เปลี่ยน role, ดู last login
- ดูทุก submission ของคนหนึ่งคน
- (ทางเลือก) "ดูในมุมนิสิต" (impersonate แบบอ่านอย่างเดียว) เพื่อช่วยแก้ปัญหา — ต้องอยู่ใน audit log

### 7.2 จัดการโจทย์
- CRUD โจทย์, ผูกกับสัปดาห์, ตั้ง open/due/close, publish/unpublish (ปุ่มเปิด/ปิด + ตั้งเวลาเปิดอัตโนมัติ)
- อัปโหลดไฟล์แจก (starter), checker, เฉลย (reference solution — ไม่แสดงต่อนิสิต)
- **Problem package (แนะนำ):** zip ที่มี `problem.yaml` + `statement.md` + `starter/` + `tests/` + `checker.mzc.mzn` + `solution.mzn` → เขียนโจทย์ใน git แบบที่ทำอยู่ใน `69_2/weekXX/workshop/` แล้วอัปโหลดทีเดียว (export กลับเป็น zip ได้)
- **Validate ก่อน publish:** รันเฉลยกับทุก test case → ต้องได้คะแนนเต็ม, บันทึก ref_time และ best-known objective; รัน starter → ควรได้ไม่เต็ม
- Clone โจทย์ (จากสัปดาห์/เทอมก่อน)
- เก็บเวอร์ชันโจทย์/checker — submission ผูกกับเวอร์ชันที่ใช้ตรวจ

### 7.3 จัดการ test data
- เพิ่ม/ลบ/เรียงลำดับ test case, ตั้ง public/hidden, weight, time limit, best-known
- อัปโหลดหลายไฟล์ทีเดียว
- แก้ test แล้วระบบเสนอ "rejudge ทั้งโจทย์?"

### 7.4 ติดตามและตรวจ
- หน้า **คิว/worker:** จำนวนงานรอ, เวลารอเฉลี่ย, worker ที่ทำงาน, SYSTEM_ERROR ล่าสุด
- ดู submission ใดก็ได้, diff ระหว่าง 2 submission
- **ตรวจความคล้าย (plagiarism):** เทียบโค้ดทุกคู่ในโจทย์เดียวกัน (normalize ชื่อตัวแปร/ช่องว่าง/คอมเมนต์ แล้ววัด similarity) หรือส่งออกไป MOSS/JPlag → แสดงคู่ที่คล้ายผิดปกติ
- สถิติโจทย์: % ผ่านแต่ละ test, จำนวนครั้งเฉลี่ย, test ที่ fail บ่อย (ช่วยปรับโจทย์)

### 7.5 Export คะแนน
- CSV / XLSX:
  - matrix: นิสิต × โจทย์ (+ รวมรายสัปดาห์ + รวมทั้งหมด + คะแนนแปลงเป็น % ตามสัดส่วนในวิชา เช่น 10%)
  - รายละเอียด: ทุก submission (เวลา, คะแนน, late)
- เลือก section / ช่วงสัปดาห์
- คอลัมน์รหัสนิสิตเป็นข้อความ (กัน Excel ตัด 0 นำหน้า)
- Export โค้ดทั้งหมดเป็น zip (เก็บเป็นหลักฐาน)
- ทุกการ export ลง audit log (ข้อมูลส่วนบุคคล)

### 7.6 อื่น ๆ
- ประกาศ (announcement) แสดงบน dashboard
- Audit log: ใครทำอะไร เมื่อไร (แก้โจทย์, แก้คะแนน, rejudge, export, เปลี่ยนสิทธิ์)

---

## 8. สถาปัตยกรรมระบบ

```
              Internet (HTTPS)
                    │
            Caddy (TLS อัตโนมัติ, จำกัดขนาด upload)
                    │
               Django web ──── PostgreSQL (ข้อมูล + คิวงาน)
                                   │
                    ┌──────────────┴──────────────┐
                 worker 1      worker 2 (… 3)          (1 core ต่อ worker)
                    │
         docker run --rm  (sandbox ต่อ 1 test case)
```

- เว็บ **ไม่มีสิทธิ์ใช้ Docker** — มีแค่ worker เท่านั้น (Docker socket = root ของเครื่อง)
- worker ดึงไฟล์ test/checker จาก storage ภายใน ไม่ผ่านเว็บ
- ไฟล์ submission/test เก็บนอก web root (ส่งผ่าน view ที่ตรวจสิทธิ์เท่านั้น)
- คิวอยู่ใน PostgreSQL (ตาราง job + `SKIP LOCKED`) — ส่วนประกอบน้อยลง 1 ตัว ดูแลง่าย; ถ้าโตขึ้นค่อยเปลี่ยนเป็น Redis ได้

**ประมาณขนาดเครื่อง (≤ 20 คน):** 20 คน × 2 โจทย์ × 5 ครั้ง × 5 test = 1,000 runs/สัปดาห์
- โจทย์ทั่วไป (ไม่กี่วินาที/test): สบาย
- โจทย์ `quality` 30 วินาที × 5 test = 2.5 นาที/submission; ถ้า 20 คนส่งพร้อมกันก่อน deadline กับ 3 worker → รอสูงสุด ~17 นาที → ตั้ง cooldown และบอกนิสิตว่าอย่าส่งนาทีสุดท้าย (เวลาส่งนับตอนรับไฟล์ ไม่ใช่ตอนตรวจเสร็จ)
- เครื่องที่ใช้จริง: **t3.small 2 vCPU / 2 GB** (ข้อ 8B) → worker 2 ตัว (จำกัด RAM ต่อ run ~600 MB); โจทย์ `quality` ที่ใช้ RAM มากให้ worker เหลือ 1 ตัวช่วงนั้น; ถ้า `-p` > 1 ต้องลดจำนวน worker ให้ core ไม่แย่งกัน

---

## 8A. Auto deploy จาก GitHub

### 8A.1 repo ทั้งหมด 3 อัน (สำคัญด้านความปลอดภัย)

| repo | เนื้อหา | การมองเห็น |
|---|---|---|
| `<user>/minizinc-grader` | โค้ดระบบ autograder, Dockerfile, compose, CI | **แนะนำ public** (ดูหมายเหตุบัญชีฟรีด้านล่าง) — ห้ามมี secret/ข้อมูลนิสิต |
| `<user>/minizinc_69-2` (โฟลเดอร์ `69_2/`) | **ทุกอย่างของวิชา**: `.tex`, สไลด์, ตัวอย่าง, starter, เฉลย, checker, hidden test, quiz/ข้อสอบ — และเป็น **repo โจทย์ของ autograder** ด้วย (ข้อ 8A.3) | **private เท่านั้น** |
| `<user>/minizinc_69-2-public` | slide PDF, ตัวอย่างในชั้นเรียน, ไฟล์การบ้าน (starter + `HOMEWORK*.md` + public data) | public — **สร้างอัตโนมัติ ห้ามแก้มือ** |

**การสร้าง repo public** (ทำแล้วใน `69_2/`):
- `publish.toml` — allowlist ของไฟล์ที่เผยแพร่ + `released_weeks` (เปิดทีละสัปดาห์) + `mode` (`pr` = เปิด PR ให้ตรวจก่อน / `push` = push ทันที)
- `tools/publish.py` — คัดลอกเฉพาะไฟล์ใน allowlist; **หยุดทันที** ถ้าเจอ `*_solution.*`, `*.mzc*`, `hidden/`, `private/`, `*.tex`, `.env` หรือนามสกุลที่ไม่อยู่ในรายการ (`.pdf .mzn .dzn .json .py .md .csv .txt .png .jpg`)
- `.github/workflows/publish.yml` — push เข้า `main` ของ repo private → สร้างเนื้อหาใหม่ทั้งหมด → commit "publish: weeks …" ไป repo public (ประวัติ/ข้อความ commit ของ repo private ไม่หลุด) ใช้ secret `PUBLIC_REPO_TOKEN` (fine-grained PAT เฉพาะ repo public: Contents + Pull requests)
- `README.md` ของแต่ละสัปดาห์ (บันทึกอาจารย์ มีค่า optimal) **ไม่ถูกเผยแพร่** — นิสิตใช้ `HOMEWORK*.md`

**ข้อตกลงการตั้งชื่อไฟล์ลับ:** เฉลย = `*_solution.mzn`, checker = `*.mzc.mzn`, ข้อมูลซ่อน = โฟลเดอร์ `hidden/`, ข้อสอบ/quiz = โฟลเดอร์ `private/`, ข้อมูลทดสอบที่แจกได้ = `workshop/data/public/` — ถึงจะเผลอใส่ pattern กว้างเกินใน `publish.toml` สคริปต์ก็จะไม่ยอม publish

**หมายเหตุสำหรับบัญชีส่วนตัว (GitHub Free):**
- repo private ได้ Actions ฟรี ~2,000 นาที/เดือน และพื้นที่ package (GHCR) private ~500 MB — runner image ที่มี OR-Tools ใหญ่หลายร้อย MB อาจเต็มเร็ว
- **Environment protection (required reviewers) ใช้กับ repo private ไม่ได้ในบัญชีฟรี** → จึงออกแบบ deploy freeze ให้อยู่ในสคริปต์เอง (ข้อ 8A.2) ไม่พึ่งฟีเจอร์นี้
- ทางที่ง่ายที่สุด: repo โค้ด + image เป็น **public** (Actions/GHCR ไม่จำกัด, โค้ดไม่มีความลับอยู่แล้ว) ส่วนความลับทั้งหมดอยู่ใน repo โจทย์ (private) และ `.env` บน server
- ถ้าอยากให้ repo โค้ด private: ตั้ง GHCR ให้ลบ tag เก่าอัตโนมัติ (เก็บ 3 tag ล่าสุด) หรือ build runner image บน server เอง
- ถ้าเปิด public: เปิด secret scanning + push protection และ Dependabot; ตั้ง branch protection ของ `main` (ห้าม force push)

> ถ้า hidden test/เฉลยเคยอยู่ใน repo ที่เป็น public แม้ชั่วคราว ข้อมูลรั่วถาวร (fork/cache) — ความลับอยู่ได้แค่ใน `minizinc_69-2` (private) และห้ามสลับ repo นั้นเป็น public

### 8A.2 Pipeline ของโค้ดระบบ
```
push / merge เข้า main
  → GitHub Actions: lint + unit test + test สิทธิ์ (IDOR) + test sandbox
  → build 3 images: web, worker, runner (MiniZinc + solver)  → push ไป GHCR (tag = git sha)
  → deploy ไป server (เลือกแบบใดแบบหนึ่งด้านล่าง)
  → server: docker compose pull → migrate DB → up -d → health check
  → health check ไม่ผ่าน → rollback เป็น tag ก่อนหน้าอัตโนมัติ
```

**วิธี deploy (เลือกตามที่ตั้ง server ภายหลัง — โค้ดเหมือนกันทุกแบบ):**

| แบบ | ใช้เมื่อ | วิธี |
|---|---|---|
| **A. Push ผ่าน SSH** | server มี IP เข้าถึงได้จาก internet (cloud VM) | Actions SSH เข้าไปรัน `deploy.sh` ด้วย deploy key ที่จำกัดคำสั่ง |
| **B. Self-hosted runner** | server อยู่หลัง firewall มหาวิทยาลัย (เข้าจากนอกไม่ได้) | ติดตั้ง GitHub runner บน server (user แยก ไม่ใช่ root) ดึงงาน deploy เอง |
| **C. Pull อัตโนมัติ** | อยากง่ายสุด | server รัน cron/timer เช็ก tag ใหม่ใน GHCR แล้ว `deploy.sh` เอง |

ใช้แบบ **A** กับ AWS EC2 แต่ส่งคำสั่งผ่าน **SSM `send-command`** แทน SSH (GitHub Actions รับสิทธิ์ AWS ด้วย OIDC role ที่ทำได้แค่สั่ง deploy เครื่องนี้) เพราะ port 22 เปิดเฉพาะ IP อาจารย์ — ข้อ 8B; ถ้าย้ายไป Hetzner ใช้ A แบบ SSH, ถ้าย้ายไป VM ในเครือข่าย KU ใช้ **B**

**กันปัญหาช่วงส่งงาน:**
- **deploy freeze:** `deploy.sh` ถาม API ของระบบก่อนว่ามีโจทย์ที่ deadline อยู่ภายใน N ชั่วโมง (เช่น 6 ชม.) หรือมีงานในคิวไหม → ถ้ามี ยกเลิก deploy อัตโนมัติ; อาจารย์ deploy เองได้ด้วย workflow แบบกดมือ (`workflow_dispatch`) ที่ใส่ `force=true`
- worker ปิดแบบ graceful: ทำงานที่ค้างให้เสร็จก่อน (หรือคืนงานกลับคิว) แล้วค่อยหยุด
- migration ต้องเข้ากันได้ย้อนหลัง 1 เวอร์ชัน (เพิ่มคอลัมน์ก่อน ลบทีหลัง) เพื่อ rollback ได้
- backup DB อัตโนมัติก่อน migrate ทุกครั้ง

**Secrets:** เก็บใน repository secrets (ARN ของ OIDC role สำหรับ deploy — ไม่มี AWS access key ถาวร, token สำหรับนำเข้าโจทย์) — ตอน push image ใช้ `GITHUB_TOKEN` ของ workflow ไม่ต้องสร้าง PAT; และบน server ในไฟล์ `.env` สิทธิ์ 600 (DB password, `SECRET_KEY`) — ไม่อยู่ใน git

### 8A.3 Sync โจทย์จาก repo วิชา `minizinc_69-2` (ทางเลือก)
- push เข้า repo โจทย์ → Actions ตรวจรูปแบบ problem package (`problem.yaml` ถูกต้อง, RunProfile อยู่ใน allowlist, เฉลยผ่าน checker แบบ local) → zip → อัปโหลดเข้า API ของระบบด้วย token ที่ทำได้แค่ "นำเข้าโจทย์เป็น draft"
- โจทย์ที่ sync เข้ามาเป็น **draft** เสมอ — admin กด validate + publish บนเว็บเอง (กันโจทย์ที่ยังไม่พร้อมหลุดไปถึงนิสิต)
- `problem.yaml` ระบุ RunProfile ได้ เช่น
  ```yaml
  code: ws05_jobshop
  week: 5
  type: quality
  run:
    solver: cp-sat
    time_limit_ms: 30000
    threads: 1
    seed: 42
  tests:
    - {file: tests/public1.dzn, visibility: public, weight: 2}
    - {file: tests/hidden1.dzn, visibility: hidden, weight: 4, time_limit_ms: 60000}
  ```

### 8A.4 สภาพแวดล้อม
- **local:** `docker compose up` รันครบชุดบนเครื่องอาจารย์ (ใช้ทดสอบโจทย์ก่อนขึ้นจริงได้ด้วย)
- **production:** server จริง
- (ถ้ามีเครื่องพอ) **staging** บนเครื่องเดียวกันคนละ port — deploy ทุก push ก่อน แล้วค่อย promote ไป production

---

## 8B. Hosting: AWS EC2 (Free plan)

**งบ:** เครดิต $100 ใช้ได้ 182 วัน (บัญชีสร้างปลาย พ.ย. 69 → หมดราวปลาย พ.ค. 70) · ช่วงใช้งานจริง ~1 ธ.ค. 69 – กลาง มี.ค. 70 (~3.5 เดือน) + ช่วงตรวจ/อุทธรณ์

| รายการ | ค่า (ประมาณ, Sydney) | หมายเหตุ |
|---|---|---|
| EC2 t3.small (x86, 2 vCPU / 2 GB) | ~$19/เดือน | **ห้ามใช้ t4g (ARM)** — MiniZinc bundle มีแค่ x86_64 |
| EBS gp3 20 GB | ~$2/เดือน | พอสำหรับ OS + image + DB (นิสิต 20 คน) |
| Public IPv4 (Elastic IP) | ~$3.6/เดือน | ใช้ Elastic IP ให้ IP คงที่สำหรับ DNS |
| **รวม** | **~$25–28/เดือน → ~$88–98 ตลอดเทอม** | Sydney แพงกว่า Singapore เล็กน้อย — **ตึงมาก ต้องคุม** |

ราคาเป็นค่าประมาณ ต้องยืนยันใน AWS Pricing Calculator

**เครื่องจริง (28 พ.ย. 69):** t3.small, Ubuntu 26.04 LTS x86_64, `ap-southeast-2` (Sydney — Free plan ของบัญชีนี้ไม่ให้ใช้ Singapore), Elastic IP `13.54.219.98`, IAM role `minizinc-grader-ec2` (`AmazonSSMManagedInstanceCore`) สำหรับ Session Manager, key `~/ssh/minizinc-grader.pem` บนเครื่องอาจารย์

**การตั้งค่าที่ต้องทำ (กันเครดิตหมดก่อนจบเทอม)**
- ตั้ง t3 เป็น **credit specification = standard** (ค่าเริ่มต้นของ t3 คือ `unlimited` ซึ่งคิดเงินเพิ่มเมื่อใช้ CPU เกิน baseline นาน ๆ) — แลกกับการโดนลด CPU เหลือ baseline ถ้าใช้หนักต่อเนื่อง ซึ่งงานตรวจ 20 คนไม่ถึง
- **AWS Budgets** แจ้งเตือนทางอีเมลที่ $30 / $60 / $85 (ใช้ฟรี)
- ไม่ใช้บริการเสียเงินอื่น: ไม่ใช้ RDS (PostgreSQL อยู่ใน docker บนเครื่องเดียวกัน), ไม่ใช้ Route 53 (ใช้ DNS ของผู้ให้บริการ domain / คณะ), ไม่ใช้ NAT Gateway / Load Balancer
- เพิ่ม **swap file 2 GB** (RAM 2 GB ตึงเมื่อ PostgreSQL + Django + MiniZinc รันพร้อมกัน); ตั้ง `shared_buffers` ของ PostgreSQL ต่ำ (~128 MB)
- Security Group: เปิด 443/80 สู่ทุกคน, 22 เฉพาะ IP อาจารย์ (My IP); เมื่อ IP เปลี่ยนให้เข้าผ่าน **SSM Session Manager** แทน
- Deploy: IP ของ GitHub Actions ไม่คงที่ จึงไม่ SSH เข้ามา — ให้ workflow ใช้ OIDC รับสิทธิ์ AWS แล้วสั่ง `ssm send-command` ให้เครื่อง pull image และรัน deploy.sh (ไม่มี SSH key ใน GitHub, ปิด port 22 ได้ถาวร)
- Backup: `pg_dump` + ไฟล์ submission รายวัน → S3 (ข้อมูลไม่กี่ร้อย MB ค่าใช้จ่ายแทบเป็นศูนย์) และเก็บสำเนาไว้นอก AWS ด้วย (เครื่องอาจารย์) เพราะบัญชีจะถูกปิดเมื่อ Free plan หมด

**ความเสี่ยงและแผนรับมือ**
- **Free plan หมด (ครบ 182 วัน หรือเครดิตหมด) → AWS ปิดบัญชีและระบบดับทันที** (กู้คืนได้ภายใน 90 วันถ้าอัปเกรดเป็น Paid)
  - ก่อน ~15 พ.ค. 70: export คะแนน + submission ทั้งหมดเก็บไว้นอก AWS
  - ถ้าเครดิตเหลือน้อยกว่าที่ต้องใช้ถึงสอบปลายภาค: ย้ายไป Hetzner CX23 (~€5.5/เดือน) หรือ VM คณะ — ใช้ docker compose + restore backup ได้ภายในไม่กี่ชั่วโมง
- RAM 2 GB อาจไม่พอกับโจทย์ optimization ขนาดใหญ่ → ตั้ง memory limit ต่อโจทย์, ลด worker เหลือ 1, เลือกข้อมูลทดสอบให้พอดีเครื่อง
- t3 เป็น burstable + shared → โจทย์วัดเวลา (สัปดาห์ 10) ให้คะแนนแบบช่วงกว้าง และรัน reference กับโมเดลนิสิตบนเครื่องเดียวกันใกล้เวลากัน
- ปีการศึกษาถัดไป: เครดิตบัญชีใหม่ใช้ไม่ได้อีก → วางแผนย้ายไป VM คณะหรือ Hetzner

---

## 9. ความปลอดภัย

### 9.1 Sandbox สำหรับโค้ดนิสิต (สำคัญที่สุด)
แต่ละ test case รันใน container ใหม่:
- `--network none`
- รันเป็น user ไม่ใช่ root, `--cap-drop ALL`, `--security-opt no-new-privileges`, seccomp default
- root filesystem read-only; ไดเรกทอรีทำงานเป็น tmpfs ขนาดจำกัด
- จำกัด `--memory` (เช่น 1–2 GB, ไม่มี swap), `--cpus 1`, `--pids-limit`
- จำกัดเวลาด้วย `--time-limit` ของ MiniZinc **และ** kill จากภายนอก (wall-clock)
- จำกัดขนาด stdout/stderr (เช่น 1 MB) ตัดส่วนเกิน
- image มีแค่ MiniZinc + solver ที่อนุญาต (ไม่มี compiler/shell tools เกินจำเป็น)
- พิจารณา gVisor (`runsc`) เพิ่มอีกชั้นถ้าทำได้

### 9.2 ปกป้อง hidden test และเฉลย
- container ที่รันโค้ดนิสิต **mount เฉพาะไฟล์ข้อมูลของ test นั้น** — ไม่มี checker, เฉลย, best-known, หรือ test อื่น (MiniZinc `include` อ่านไฟล์ใน container ได้ จึงต้องไม่มีอะไรให้อ่าน)
- checker รันใน container แยก (sandbox B) ที่ไม่มีโค้ดนิสิต รับแค่ `solution.dzn` ที่ระบบสร้างเอง
- **hidden test ไม่แสดง stdout/stderr/compile message** — เพราะนิสิตเขียนโมเดลให้พิมพ์ข้อมูลออกมา หรือ `assert` ให้ error message มีข้อมูลได้
- เปลี่ยน/สุ่มชุดข้อมูลซ่อนบ้างข้ามปี; มี hidden test หลายชุดกันการ hardcode คำตอบ
- cooldown/จำกัดจำนวนส่ง กันการค่อย ๆ เดาข้อมูลซ่อนจากผล PASS/FAIL

### 9.3 Web application
- HTTPS เท่านั้น + HSTS; cookie `Secure`, `HttpOnly`, `SameSite=Lax`; session หมดอายุ
- CSRF (Django มีในตัว); security headers (CSP, X-Frame-Options, X-Content-Type-Options)
- **ตรวจสิทธิ์ระดับ object ทุก view** — นิสิตเปิด `/submission/<id>` ของคนอื่นต้องได้ 404 (IDOR เป็นช่องโหว่ที่พบบ่อยที่สุดของระบบแบบนี้ → เขียน test อัตโนมัติ)
- ใช้ ID แบบสุ่ม (UUID) ใน URL ของ submission/ไฟล์
- Upload: จำกัดขนาด (เช่น 256 KB), ตรวจนามสกุล + UTF-8, ไม่ใช้ชื่อไฟล์จากผู้ใช้ในการเก็บ (ตั้งชื่อเอง)
- แสดงโค้ด/ข้อความ checker แบบ escape เสมอ; Markdown โจทย์ผ่าน sanitizer
- Rate limit ที่ login, submit, และ API
- หน้า admin: บังคับ 2FA สำหรับบัญชี break-glass, จำกัดเข้าจากเครือข่าย KU/VPN ได้
- Secrets (OIDC client secret, DB password, Django SECRET_KEY) ใน environment/secret file ไม่อยู่ใน git
- อัปเดต dependency และ base image เป็นระยะ

### 9.4 ข้อมูลส่วนบุคคล (PDPA)
- เก็บเท่าที่จำเป็น (รหัสนิสิต, ชื่อ, อีเมล, หมู่เรียน)
- แจ้ง privacy notice สั้น ๆ ตอน login ครั้งแรก
- นโยบายเก็บข้อมูล: เก็บถึงหลังประกาศเกรด + ระยะอุทธรณ์ แล้วลบ/anonymize
- export ต้องเป็น admin และบันทึก log

### 9.5 Availability และการกู้คืน
- Backup PostgreSQL + ไฟล์ submission ทุกวัน (เข้ารหัส, เก็บนอกเครื่อง), ทดสอบกู้คืนอย่างน้อย 1 ครั้ง
- Health check + แจ้งเตือนเมื่อ worker ตาย/คิวค้าง/ดิสก์ใกล้เต็ม
- ถ้าระบบล่มก่อน deadline: admin ขยาย due_at ทั้งโจทย์ได้ในคลิกเดียว
- เวลา `submitted_at` ใช้เวลาเซิร์ฟเวอร์ตอนรับไฟล์ ไม่ใช่ตอนตรวจเสร็จ (คิวยาวไม่ทำให้นิสิตเสียสิทธิ์)

---

## 10. แผนการพัฒนา (Roadmap)

> ⚠️ เปิดเรียน 1 ธ.ค. 69 และการบ้านสัปดาห์ 1 ส่งก่อน 8 ธ.ค. — ต้องมี MVP ภายใน ~10 วัน
> ยังไม่มี server → ระหว่างนี้พัฒนา/ทดสอบด้วย `docker compose` บนเครื่องอาจารย์ แล้วต้องได้ VM **ภายใน ~5 ธ.ค.** เพื่อตั้ง HTTPS และ deploy pipeline ให้ทัน
> ถ้า server ไม่ทันจริง ๆ: เก็บการบ้านสัปดาห์ 1 ด้วยวิธีเดิม (เช่น Google Classroom) แล้ว import เข้า autograder ตรวจย้อนหลังได้

| Phase | ภายใน | ขอบเขต |
|---|---|---|
| **1 MVP** | 8 ธ.ค. 69 (การบ้านสัปดาห์ 1) | login รหัสผ่าน (admin ออกรหัสเริ่มต้น) + 2FA admin, import รายชื่อ, โจทย์ `satisfy`/`optimal`, test public/hidden, checker `.mzc`, RunProfile พื้นฐาน (solver, เวลา, `-p`, `-r`) + แสดงคำสั่งให้นิสิต, sandbox, ส่ง/ดูผล/ดูคะแนน, best-submission, deadline, export CSV, CI build + deploy แบบ A/B, backup |
| **2** | ~22 ธ.ค. 69 | problem package (zip) + sync จาก repo โจทย์, validate ก่อน publish, ปุ่ม "ลองรัน", rejudge, cooldown/จำกัดส่ง, late policy + extension, override, audit log, หน้าคิว, deploy freeze + rollback อัตโนมัติ |
| **3** | ก่อนสัปดาห์ 5–6 | โจทย์ `quality` (intermediate solutions + สูตรคะแนน gap), best-known, RunProfile เต็ม (`-f`, `-O`, `--statistics`, allowlist option), leaderboard นิรนาม, ตรวจความคล้าย |
| **4** | ก่อนสัปดาห์ 10 | โจทย์ `performance` (วัดเวลา), โจทย์ `-a`/`-n` + Python checker, สถิติโจทย์, XLSX export |
| (ภายหลัง) | — | sandbox Python สำหรับสัปดาห์ 11, impersonate, clone ข้ามเทอม, staging |

---

## 11. คำถามที่ต้องตัดสินใจ

**ตัดสินแล้ว (28 พ.ย. 69):** login ด้วยรหัสผ่านที่ admin ออกให้ (ยกเลิก Google login) · auto deploy จาก GitHub · นิสิต ≤ 20 คน · solver/option ตั้งได้ต่อโจทย์ ให้ตรงกับ live demo · MiniZinc 2.11 · repo ใต้บัญชี GitHub ส่วนตัว · host = AWS EC2 t3.small บน Free plan (เครดิต $100 / 182 วัน, งบหลังจากนั้น ≤ 300 บาท/เดือน)

ยังเหลือ:
1. Domain: ขอ subdomain ของคณะ (ฟรี) หรือซื้อเอง? ต้องได้ภายใน ~5 ธ.ค. สำหรับ HTTPS (ระหว่างนี้ใช้ `13-54-219-98.sslip.io`)
2. repo โค้ดระบบ: public (แนะนำ, ง่ายกับบัญชีฟรี) หรือ private?
3. ส่งช้า: ไม่รับเลย หรือหักคะแนน?
4. ถ้านิสิตทำได้ดีกว่า best-known แล้วอัปเดตค่า — คะแนนของคนอื่นที่ได้ไปแล้วจะลดลงได้หรือไม่ (แนะนำ: ไม่ลด ใช้ค่าใหม่เฉพาะ submission หลังจากนั้น หรือใช้ max ของสองแบบ)
5. ต้องการให้นิสิตเห็นผล hidden test ทันที หรือเห็นหลัง deadline?
6. จำกัดจำนวนครั้งส่งเท่าไร (หรือแค่ cooldown)?
7. ต้องใช้ระบบเดียวกันสำหรับ quiz หรือ project checkpoint ด้วยไหม (ตอนนี้ออกแบบไว้สำหรับการบ้านเท่านั้น)

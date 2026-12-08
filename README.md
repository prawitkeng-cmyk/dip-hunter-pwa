# Dip Hunter PWA — ระบบสแกนหุ้นและกองทุนย่อตัวในขาขึ้น (Buy-the-Dip Screener)

เว็บแอปพลิเคชัน **Progressive Web App (PWA)** แบบ Mobile-First Dark Mode สำหรับคัดกรองโอกาส **"ซื้อตอนย่อในเทรนด์ขาขึ้น"** ครอบคลุม 4 ตลาดหลัก หมวดละ **Top 10** พร้อมอัปเดตข้อมูลอัตโนมัติทุกเช้าผ่าน **GitHub Actions** และโฮสต์ฟรีบน **GitHub Pages**

ออกแบบ UI/UX และระบบแจ้งเตือนให้เชื่อมต่อโดยตรงกับโปรเจกต์เดิม [`stock-alert-pwa`](https://github.com/prawitkeng-cmyk/stock-alert-pwa) (Google Sheets + LINE OA)

---

## จุดเด่นและหลักการคัดกรอง (Screening Logic)

| หมวดหมู่ | แหล่งข้อมูล | สินทรัพย์ที่สแกน |
| :--- | :--- | :--- |
| **🇺🇸 หุ้นนอก (US Stocks)** | `yfinance` | หุ้นผู้นำ S&P 500 / Nasdaq 100 (~104 ตัว) |
| **🇹🇭 หุ้นไทย (Thai Stocks)** | `yfinance` (`.BK`) | หุ้นสภาพคล่องสูงกลุ่ม SET100 (~104 ตัว) |
| **🌍 กองทุนนอก (Foreign ETFs)** | `yfinance` | ETF สหรัฐฯ, เซกเตอร์, เทคโนโลยี, ทองคำ, เอเชีย (~55 ตัว) |
| **🏛️ กองทุนไทย (Thai Mutual Funds)** | Finnomena v2 Public API (+ SEC Open API เสริม) | กองทุนรวมไทยยอดนิยม (~68 กองทุน) |

### เกณฑ์คัดกรองหลัก & สูตร 3 ด่าน (ดูทาง • รอย่อ • ลั่นไก)
1. **เทรนด์ขาขึ้นแข็งแกร่ง:** ผลตอบแทนรอบ 1 ปี (หรือการปรับขึ้นจากจุดต่ำสุด 52 สัปดาห์ถึงจุดสูงสุด) **มากกว่า +50%**
2. **จังหวะย่อตัว (Pullback Zone):** ราคาปัจจุบันย่อตัวจากจุดสูงสุดในรอบ 1–2 เดือน (30–60 วัน) อยู่ที่ **-10% ถึง -20%**
3. **Dip Score (0–100):** จัดอันดับความน่าสนใจจาก 5 ปัจจัย (ผสานสูตร 3 ด่าน)
   - **Pullback Sweet Spot (25 คะแนน):** ย่อตัวในโซน -10% ถึง -20%
   - **ด่าน 1 • ดูทาง — EMA 200 Integrity (20 คะแนน):** ราคาปัจจุบันยังยืนเหนือเส้น EMA 200
   - **ด่าน 2 • รอย่อ — RSI(14) Pullback Zone (20 คะแนน):** ค่า RSI อยู่ในโซนพักตัวสวย (30–50)
   - **ด่าน 3 • ลั่นไก — MACD (12, 26, 9) Trigger (20 คะแนน):** เส้น MACD ตัดขึ้นเหนือ Signal (ลั่นไก), ยืนเหนือ Signal หรือกำลังงัดกลับขึ้น (จ่อตัดขึ้น) พร้อมกราฟ MACD 60 วันในหน้า Detail Drawer และคำนวณจุด **Stop Loss แนะนำ**
   - **1Y Momentum Strength (15 คะแนน):** ความแข็งแกร่งของเทรนด์ขาขึ้นในรอบ 1 ปี
4. **Progressive Relaxed Filter:** หากหมวดใดมีตัวที่ผ่านเกณฑ์หลัก `+50%` ไม่ครบ 10 ตัว ระบบจะติดป้าย **`Relaxed Filter`** (หรือ **`Near Miss`**) และค่อยๆ ลดเกณฑ์ลงมา (`> +30%`, `> +20%`, `> +15%`) เพื่อเติมให้ครบ Top 10 โดยจัดเรียงตัวที่ผ่าน **`Strict Match`** ไว้ด้านบนสุดเสมอ

---

## โครงสร้างไฟล์ (Project Structure)

```text
dip-hunter-pwa/
├── index.html                        # หน้าเว็บหลัก PWA (Mobile-First Dark Mode)
├── styles.css                        # Vanilla CSS Design System (รองรับ Dark / Navy / Emerald / Light)
├── app.js                            # ตัวกรอง Real-time, Mini Sparkline 60D, Detail Drawer, Stock Alert Sync
├── manifest.json                     # PWA Manifest สำหรับติดตั้งลงมือถือ
├── sw.js                             # Service Worker รองรับการใช้งานแบบ Offline Cache
├── icon.svg / icon-192.png / icon-512.png
├── data/
│   └── screener_results.json         # ผลสแกนล่าสุด (อัปเดตอัตโนมัติโดย GitHub Actions)
├── scripts/
│   ├── universe.py                   # รายชื่อ Ticker และรหัสกองทุนไทยทั้ง 4 หมวด
│   └── scan_market.py                # สคริปต์ Python ดึงข้อมูล วิเคราะห์ และบันทึก JSON
├── tests/
│   └── test_screener.py              # Unit tests ตรวจสอบสูตร EMA200, RSI(14), Dip Score และ Relaxed Filter
├── requirements.txt
└── .github/workflows/
    └── daily-scan.yml                # GitHub Actions รันทุกวัน 06:00 น. ICT (23:00 UTC)
```

---

## วิธีรันและทดสอบในเครื่อง (Local Setup)

```bash
# 1. ติดตั้งไลบรารี Python
pip install -r requirements.txt

# 2. รันสแกนตลาดจริง (ใช้เวลาประมาณ 2-3 นาที)
python scripts/scan_market.py --output data/screener_results.json

# (หรือสร้าง Mock Data แบบออฟไลน์ใน 1 วินาที)
python scripts/scan_market.py --mock --output data/screener_results.json

# 3. รัน Unit Tests
python -m unittest discover -s tests -v

# 4. เปิดพรีวิวหน้าเว็บแบบ Local Server
python -m http.server 8080
# จากนั้นเปิด http://localhost:8080
```

---

## คู่มือเปิด GitHub Actions และ Deploy บน GitHub Pages

### ขั้นที่ 1: อัปโหลดโค้ดขึ้น GitHub Repository ใหม่
สร้าง Repository ใหม่ชื่อ `dip-hunter-pwa` บน GitHub แล้ว Push ไฟล์ทั้งหมดขึ้น branch `main`:
```bash
git init
git add .
git commit -m "feat: initial Dip Hunter PWA"
git branch -M main
git remote add origin https://github.com/prawitkeng-cmyk/dip-hunter-pwa.git
git push -u origin main
```

### ขั้นที่ 2: เปิดสิทธิ์ให้ GitHub Actions Commit ไฟล์อัตโนมัติ
1. ไปที่ **Settings → Actions → General** ใน Repository ของคุณ
2. เลื่อนลงไปที่หัวข้อ **Workflow permissions**
3. เลือก **Read and write permissions** แล้วกด **Save**
4. *(ไม่บังคับ)* หากมีคีย์ SEC Thailand Open API สามารถเพิ่ม Secret ชื่อ `SEC_API_KEY` ได้ที่ **Settings → Secrets and variables → Actions** (ถ้าไม่ใส่ ระบบจะดึงจาก Finnomena v2 Public API ให้อัตโนมัติ)
5. ไปที่แท็บ **Actions → Daily Market Dip Scan → Run workflow** เพื่อทดสอบรันครั้งแรกทันที (หลังจากนั้นระบบจะรันเองทุกวันเวลา **06:00 น. ICT**)

### ขั้นที่ 3: เปิด GitHub Pages
1. ไปที่ **Settings → Pages**
2. ใต้หัวข้อ **Build and deployment → Source** เลือก **Deploy from a branch**
3. เลือก Branch **`main`** และ Folder **`/ (root)`** แล้วกด **Save**
4. รอประมาณ 30–60 วินาที เว็บแอป PWA จะพร้อมใช้งานที่:
   `https://prawitkeng-cmyk.github.io/dip-hunter-pwa/`
5. เปิดลิงก์บนมือถือ (Chrome / Safari) แล้วกด **"ติดตั้งแอป"** หรือ **"Add to Home Screen"**

---

## การเชื่อมต่อแจ้งเตือนกับ `stock-alert-pwa` (Google Sheets / LINE OA)

1. กดปุ่ม **⚙️ ตั้งค่า** มุมขวาบนของ Dip Hunter PWA
2. ตรวจสอบช่อง **Google Apps Script Web App URL** (ค่าเริ่มต้นเชื่อมไว้กับ Apps Script ของ `stock-alert-pwa` แล้ว หรือวาง URL ของคุณเอง) แล้วกด **🔍 ทดสอบ Apps Script**
3. เมื่อเจอหุ้น/กองทุนที่ถูกใจ ให้กดปุ่ม **🔔 เพิ่มเข้าแจ้งเตือน** บนการ์ด ระบบจะคำนวณ **เป้าซื้อ (แนวรับ/EMA200)** และ **เป้าขาย (High 60D)** ให้อัตโนมัติ พร้อมส่งลง Google Sheets `Watchlist` ทันทีในคลิกเดียว

---

## ระบบส่งรายงาน PDF อัตโนมัติทาง Email (แยกทั้ง 4 หมวดหมู่)

ระบบจะสแกนแต่ละหมวดแยกกัน สร้างไฟล์ **PDF หน้าเดียว (Top 10 + แผนราคา แนวรับ / Stop Loss / เป้าขาย)** และส่งเข้าอีเมลให้อัตโนมัติเฉพาะวันทำการของตลาดนั้นๆ (ข้ามวันเสาร์-อาทิตย์และวันหยุดตลาดอัตโนมัติ รวมถึงปรับเวลา DST ตลาดสหรัฐฯ อัตโนมัติ):

| หมวดหมู่ | Workflow | ตารางเวลาส่งอัตโนมัติ (เวลาตลาด +30 นาที • เวลาไทย ICT) |
| :--- | :--- | :--- |
| **🇹🇭 หุ้นไทย (SET100)** | [`thai-stocks-report.yml`](.github/workflows/thai-stocks-report.yml) | จันทร์–ศุกร์ วันละ 2 ครั้ง: **10:30 น.** (เปิดตลาด +30 นาที) & **17:00 น.** (ปิดตลาด +30 นาที) |
| **🇺🇸 หุ้นอเมริกา (US Stocks)** | [`us-stocks-report.yml`](.github/workflows/us-stocks-report.yml) | จันทร์–ศุกร์ วันละ 2 ครั้ง: **22:00 น.** (เปิดตลาด +30 นาที) & **06:00 น.** (สรุปเช้าหลังตลาดปิด) |
| **🌍 กองทุนนอก (Foreign ETFs)** | [`foreign-etfs-report.yml`](.github/workflows/foreign-etfs-report.yml) | อัปเดตวันละ 1 ครั้ง (ช่วงสาย/บ่ายวันถัดไป) → จันทร์–ศุกร์ **14:00 น.** (ก่อนเวลาตัดรอบซื้อขาย **15:30 น.**) |
| **🏛️ กองทุนไทย (NAV)** | [`thai-funds-report.yml`](.github/workflows/thai-funds-report.yml) | อัปเดตวันละ 1 ครั้ง (ช่วงค่ำ) → จันทร์–ศุกร์ **20:30 น.** (หลัง NAV ค่ำ +30 นาที • ยึดตัดรอบซื้อขาย **15:30 น.**) |

### วิธีตั้งค่า GitHub Secrets เพื่อเปิดใช้งานการส่งอีเมล (ทำครั้งเดียว)
1. เปิด **2-Step Verification** ในบัญชี Google ของคุณ แล้วสร้าง **App Password** ที่ [myaccount.google.com/apppasswords](https://myaccount.google.com/apppasswords) (ตั้งชื่อเช่น `Dip Hunter GitHub`) จะได้รหัสผ่าน 16 ตัวอักษร
2. เข้าไปที่ GitHub Repository → **Settings → Secrets and variables → Actions → New repository secret** แล้วเพิ่ม Secret 2 ตัว:
   * `GMAIL_USER` = อีเมล Gmail ผู้ส่ง (เช่น `prawitkeng@gmail.com`)
   * `GMAIL_APP_PASSWORD` = รหัส App Password 16 ตัวอักษรที่ได้จากข้อ 1
   * *(ไม่บังคับ)* `REPORT_TO_EMAIL` = อีเมลผู้รับ (ค่าเริ่มต้นตั้งไว้ที่ `prawitkeng@gmail.com`)
3. ทดสอบส่งทันทีได้ที่แท็บ **Actions** → เลือก Workflow ของหมวดที่ต้องการ → **Run workflow**


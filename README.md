# US Stock AI Alert (Discord + GitHub Actions)

บอทเฝ้าดูราคาหุ้นเมกาตัวใหญ่ๆ และ **S&P 500 (`^GSPC`, `VOO`)** แบบอัตโนมัติฟรีๆ ผ่าน GitHub Actions
เมื่อพบตัวที่ราคาลดลงจากจุดสูงสุดรอบ 1 ปีเกิน 10% หรือค่า RSI ต่ำกว่า 35 จะให้ **Gemini AI** อ่านข่าวล่าสุดและสรุปเป็นภาษาไทยส่งเข้า **Discord**

## วิธีตั้งค่า (ทำครั้งเดียว ใช้ฟรีตลอด)

### 1. สร้าง Discord Webhook
1. เปิด Discord เข้าเซิร์ฟเวอร์ของคุณ (หรือสร้างเซิร์ฟเวอร์ส่วนตัวไว้คนเดียว)
2. ไปที่ **การตั้งค่าช่อง (Edit Channel)** > **การผสานรวม (Integrations)** > **Webhooks**
3. กด **New Webhook** > ตั้งชื่อตามใจชอบ > กด **Copy Webhook URL** เก็บไว้

### 2. ขอ Gemini API Key (ฟรี)
1. ไปที่ [Google AI Studio](https://aistudio.google.com/apikey)
2. ล็อกอินด้วยบัญชี Google แล้วกด **Create API Key**
3. คัดลอก API Key เก็บไว้

### 3. อัปโหลดขึ้น GitHub และใส่ Secrets
1. สร้าง Repository ใหม่บน GitHub (ตั้งเป็น Private ได้) แล้วอัปโหลดไฟล์ทั้งหมดในโฟลเดอร์นี้ขึ้นไป
2. ในหน้า Repository บน GitHub ไปที่ **Settings** > **Secrets and variables** > **Actions**
3. กด **New repository secret** เพิ่ม 2 ตัวนี้:
   - `DISCORD_WEBHOOK_URL` = วาง URL จากข้อ 1
   - `GEMINI_API_KEY` = วาง Key จากข้อ 2

### 4. ทดสอบรันครั้งแรก
1. ไปที่แท็บ **Actions** บน GitHub
2. เลือก **US Stock AI Alert** ทางซ้ายมือ
3. กดปุ่ม **Run workflow** เพื่อทดสอบได้ทันที (หลังจากนั้นระบบจะรันอัตโนมัติทุกๆ 4 ชั่วโมงในวันจันทร์–ศุกร์)

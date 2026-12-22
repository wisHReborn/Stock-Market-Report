import os
import time
import requests
import pandas as pd
import yfinance as yf
from datetime import datetime, timezone, timedelta

# ==========================================
# ตั้งค่า Watchlist (หุ้นดัง + S&P 500)
# ==========================================
WATCHLIST = {
    "^GSPC": "S&P 500 Index",
    "VOO": "Vanguard S&P 500 ETF",
    "QQQ": "Invesco QQQ (NASDAQ 100)",
    "AAPL": "Apple",
    "MSFT": "Microsoft",
    "NVDA": "NVIDIA",
    "GOOGL": "Alphabet (Google)",
    "AMZN": "Amazon",
    "META": "Meta Platforms",
    "TSLA": "Tesla",
}

# เกณฑ์ความ "ถูก" (ปรับแต่งได้)
DRAWDOWN_THRESHOLD = -10.0  # ราคาตกลงมาจากจุดสูงสุดรอบ 1 ปี เกิน 10% (เช่น -10.0)
RSI_THRESHOLD = 35.0        # ค่า RSI ต่ำกว่า 35 (เข้าเขตขายมากเกินไป)

DISCORD_WEBHOOK_URL = os.environ.get("DISCORD_WEBHOOK_URL", "").strip()
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "").strip()


def calculate_rsi(series: pd.Series, period: int = 14) -> float:
    """คำนวณค่า RSI (Relative Strength Index)"""
    delta = series.diff()
    gain = delta.clip(lower=0)
    loss = -delta.clip(upper=0)

    avg_gain = gain.rolling(window=period, min_periods=period).mean()
    avg_loss = loss.rolling(window=period, min_periods=period).mean()

    rs = avg_gain / avg_loss
    rsi = 100 - (100 / (1 + rs))
    return float(rsi.iloc[-1])


def get_available_gemini_model() -> str | None:
    """ดึงรายชื่อโมเดล Gemini ที่ใช้งานได้จริงจาก API Key"""
    url = f"https://generativelanguage.googleapis.com/v1beta/models?key={GEMINI_API_KEY}"
    try:
        resp = requests.get(url, timeout=15)
        resp.raise_for_status()
        models = resp.json().get("models", [])
        candidates = [
            m["name"] for m in models
            if "generateContent" in m.get("supportedGenerationMethods", [])
        ]
        # เลือกโมเดลตระกูล flash สำหรับข้อความ (หลีกเลี่ยงโมเดลเฉพาะทาง เช่น image, tts, audio)
        excluded = ("image", "tts", "audio", "robotics", "computer")
        for c in candidates:
            name_lower = c.lower()
            if "flash" in name_lower and not any(ex in name_lower for ex in excluded):
                return c
        return candidates[0] if candidates else None
    except Exception:
        return None


def analyze_batch_with_gemini(items: list[dict]) -> dict[str, str]:
    """ส่งข้อมูลหุ้นที่เข้าเกณฑ์ทั้งหมดให้ Gemini AI สรุปในคำขอเดียว (ลดปัญหา Rate Limit 429)"""
    if not GEMINI_API_KEY or not items:
        return {}

    model_name = get_available_gemini_model()
    if not model_name:
        return {}

    sections = []
    for item in items:
        news_text = "\n  - ".join(item["news"][:3]) if item["news"] else "ไม่มีข่าวล่าสุด"
        sections.append(
            f"[{item['symbol']}] {item['name']} | ราคา ${item['price']:.2f} | ลดลง {item['drawdown']:.2f}% | RSI {item['rsi']:.1f}\n"
            f"  ข่าวล่าสุด:\n  - {news_text}"
        )

    prompt = (
        "คุณเป็นผู้ช่วยวิเคราะห์ข่าวการเงิน สรุปสั้นๆ เป็นภาษาไทยสำหรับแต่ละหุ้นด้านล่าง "
        "(ตัวละไม่เกิน 2-3 บรรทัด ว่ามีข่าวอะไรเด่น และเป็นการลงระยะสั้นหรือมีประเด็นเฉพาะตัว)\n"
        "ให้ขึ้นต้นแต่ละตัวด้วยรูปแบบ `SYMBOL: คำอธิบาย` เท่านั้น\n\n"
        + "\n\n".join(sections)
    )

    url = f"https://generativelanguage.googleapis.com/v1beta/{model_name}:generateContent?key={GEMINI_API_KEY}"
    payload = {"contents": [{"parts": [{"text": prompt}]}]}

    for attempt in range(3):
        try:
            resp = requests.post(url, json=payload, timeout=30)
            if resp.status_code in (429, 503) and attempt < 2:
                time.sleep(5)
                continue
            resp.raise_for_status()
            text = resp.json()["candidates"][0]["content"]["parts"][0]["text"].strip()

            summaries = {}
            for line in text.splitlines():
                line = line.strip()
                if ":" in line:
                    sym, desc = line.split(":", 1)
                    sym = sym.strip().strip("*`[]")
                    summaries[sym] = desc.strip()
            return summaries
        except Exception:
            if attempt == 2:
                print(f"Gemini Error ({model_name}): {getattr(resp, 'status_code', '')} {getattr(resp, 'text', '')}")
                return {}
            time.sleep(5)
    return {}


def send_discord_alert(alerts: list[dict]) -> None:
    """ส่งข้อความแจ้งเตือนเข้า Discord"""
    if not DISCORD_WEBHOOK_URL:
        print("ไม่พบ DISCORD_WEBHOOK_URL — พิมพ์ผลลัพธ์ออกหน้าจอแทน:")
        for a in alerts:
            print(a)
        return

    bkk_time = datetime.now(timezone(timedelta(hours=7))).strftime("%d/%m/%Y %H:%M น.")

    if not alerts:
        # ส่งข้อความสั้นๆ เฉพาะตอนรันเทสหรืออยากให้รู้ว่าบอทยังทำงานอยู่ (ปิดได้ถ้าไม่อยากให้รก)
        print(f"[{bkk_time}] ยังไม่พบหุ้น/ETF ที่เข้าเกณฑ์ราคาถูก")
        return

    embeds = []
    for item in alerts[:10]:  # Discord จำกัด 10 embeds ต่อ 1 ข้อความ
        embeds.append({
            "title": f"📉 {item['name']} ({item['symbol']}) เข้าเกณฑ์น่าจับตา!",
            "color": 15158332 if item["drawdown"] <= -15 else 15105570,
            "fields": [
                {"name": "ราคาปัจจุบัน", "value": f"${item['price']:,.2f}", "inline": True},
                {"name": "จากจุดสูงสุด 1 ปี", "value": f"{item['drawdown']:.2f}%", "inline": True},
                {"name": "RSI (14)", "value": f"{item['rsi']:.1f}", "inline": True},
                {"name": "🤖 AI วิเคราะห์ข่าว", "value": item["ai_summary"][:1000], "inline": False},
            ],
            "footer": {"text": f"อัปเดตเมื่อ {bkk_time}"}
        })

    payload = {
        "username": "US Stock AI Alert",
        "content": f"🔔 **พบ {len(alerts)} รายการที่ราคาปรับตัวลงน่าสนใจ**",
        "embeds": embeds
    }

    resp = requests.post(DISCORD_WEBHOOK_URL, json=payload, timeout=15)
    resp.raise_for_status()
    print(f"ส่งแจ้งเตือนเข้า Discord สำเร็จ ({len(alerts)} รายการ)")


def main():
    alerts = []

    for symbol, name in WATCHLIST.items():
        try:
            ticker = yf.Ticker(symbol)
            hist = ticker.history(period="1y")

            if hist.empty or len(hist) < 20:
                print(f"ข้าม {symbol}: ข้อมูลไม่เพียงพอ")
                continue

            current_price = float(hist["Close"].iloc[-1])
            high_52w = float(hist["High"].max())
            drawdown = ((current_price - high_52w) / high_52w) * 100.0
            rsi = calculate_rsi(hist["Close"])

            print(f"{symbol:6s} | ราคา: {current_price:8.2f} | Drawdown: {drawdown:6.2f}% | RSI: {rsi:5.1f}")

            if drawdown <= DRAWDOWN_THRESHOLD or rsi <= RSI_THRESHOLD:
                raw_news = ticker.news or []
                news_titles = []
                for n in raw_news:
                    # yfinance เวอร์ชันใหม่เก็บ title ใน content หรือระดับบนสุด
                    title = n.get("title") or n.get("content", {}).get("title")
                    if title:
                        news_titles.append(title)

                alerts.append({
                    "symbol": symbol,
                    "name": name,
                    "price": current_price,
                    "drawdown": drawdown,
                    "rsi": rsi,
                    "news": news_titles,
                    "ai_summary": "",
                })

        except Exception as e:
            print(f"เกิดข้อผิดพลาดกับ {symbol}: {e}")

    if alerts:
        summaries = analyze_batch_with_gemini(alerts)
        for item in alerts:
            fallback_news = "\n".join([f"• {t}" for t in item["news"][:2]]) if item["news"] else "ไม่มีข่าวล่าสุด"
            item["ai_summary"] = summaries.get(item["symbol"], f"📰 ข่าวล่าสุด:\n{fallback_news}")

    send_discord_alert(alerts)


if __name__ == "__main__":
    main()

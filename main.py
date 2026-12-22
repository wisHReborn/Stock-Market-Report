import os
import time
import requests
import pandas as pd
import yfinance as yf
from datetime import datetime, timezone, timedelta

# ==========================================
# ตั้งค่าเกณฑ์คัดกรอง "ของดีราคาถูก"
# ==========================================
DRAWDOWN_THRESHOLD = -15.0  # ลดลงจากจุดสูงสุดรอบ 1 ปี เกิน 15%
RSI_THRESHOLD = 42.0        # ค่า RSI (14 วัน) ต่ำกว่า 42
MAX_ALERTS = 8              # คัดตัวที่โดดเด่นสุดไม่เกิน 8 ตัวต่อรอบ (กัน Discord ล้น)

DISCORD_WEBHOOK_URL = os.environ.get("DISCORD_WEBHOOK_URL", "").strip()
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "").strip()


def get_all_tickers() -> list[str]:
    """ดึงรายชื่อหุ้น S&P 500, NASDAQ, ETFs, หุ้นไทย SET, ฮ่องกง และคริปโต"""
    tickers = {
        # ดัชนี & ETFs สหรัฐฯ (รวม S&P 500, NASDAQ, Dow Jones, Russell 2000)
        "^GSPC", "^DJI", "VOO", "QQQ", "DIA", "IWM", "SCHD", "SMH", "SOXX", "XLE", "XLF", "GLD",
        # หุ้นเด่น NASDAQ / US
        "AAPL", "MSFT", "NVDA", "GOOGL", "AMZN", "META", "TSLA", "AVGO", "COST", "NFLX", "AMD", "PLTR",
        # หุ้นไทย (SET)
        "PTT.BK", "AOT.BK", "DELTA.BK", "ADVANC.BK", "BDMS.BK", "CPALL.BK",
        "SCB.BK", "KBANK.BK", "BBL.BK", "GULF.BK", "PTTEP.BK", "TRUE.BK",
        # หุ้นฮ่องกง / จีน
        "0700.HK", "9988.HK", "3690.HK", "1810.HK",
        # คริปโต
        "BTC-USD", "ETH-USD", "SOL-USD", "BNB-USD", "XRP-USD",
    }

    # ดึงรายชื่อ S&P 500 ทั้งหมดจาก GitHub Datasets
    try:
        df_sp = pd.read_csv("https://raw.githubusercontent.com/datasets/s-and-p-500-companies/main/data/constituents.csv")
        for sym in df_sp["Symbol"].tolist():
            tickers.add(str(sym).replace(".", "-"))
    except Exception as e:
        print(f"ดึงรายชื่อ S&P 500 ไม่สำเร็จ: {e}")

    return sorted(tickers)


def calculate_rsi(series: pd.Series, period: int = 14) -> float:
    """คำนวณค่า RSI (Relative Strength Index)"""
    delta = series.diff()
    gain = delta.clip(lower=0)
    loss = -delta.clip(upper=0)

    avg_gain = gain.rolling(window=period, min_periods=period).mean()
    avg_loss = loss.rolling(window=period, min_periods=period).mean()

    rs = avg_gain / avg_loss
    rsi = 100 - (100 / (1 + rs))
    val = rsi.iloc[-1]
    return float(val) if pd.notna(val) else 50.0


def get_available_gemini_models() -> list[str]:
    """ดึงรายชื่อโมเดล Gemini สำหรับข้อความที่ใช้งานได้จริง เรียงตามลำดับความน่าใช้"""
    url = f"https://generativelanguage.googleapis.com/v1beta/models?key={GEMINI_API_KEY}"
    try:
        resp = requests.get(url, timeout=15)
        resp.raise_for_status()
        models = resp.json().get("models", [])
        excluded = ("image", "tts", "audio", "robotics", "computer", "embedding", "aqa")
        candidates = [
            m["name"] for m in models
            if "generateContent" in m.get("supportedGenerationMethods", [])
            and not any(ex in m["name"].lower() for ex in excluded)
        ]
        # จัดลำดับ: เอา flash ที่ไม่ใช่ exp/preview ขึ้นก่อน, ตามด้วย flash อื่นๆ, แล้วค่อย pro
        stable_flash = [c for c in candidates if "flash" in c.lower() and "exp" not in c.lower() and "preview" not in c.lower()]
        other_flash = [c for c in candidates if "flash" in c.lower() and c not in stable_flash]
        others = [c for c in candidates if c not in stable_flash and c not in other_flash]
        return stable_flash + other_flash + others
    except Exception:
        return []


def analyze_batch_with_gemini(items: list[dict]) -> tuple[dict[str, dict], str]:
    """ส่งข้อมูลหุ้นที่เข้าเกณฑ์ทั้งหมดให้ Gemini AI แปลข่าว วิเคราะห์ และคัดตัวน่าเก็งกำไร"""
    if not GEMINI_API_KEY:
        return {}, "ยังไม่ได้ตั้งค่า GEMINI_API_KEY"
    if not items:
        return {}, ""

    models = get_available_gemini_models()
    if not models:
        return {}, "ไม่พบโมเดล Gemini ที่ใช้งานได้"

    sections = []
    for item in items:
        news_text = "\n  - ".join(item["news"][:3]) if item["news"] else "ไม่มีข่าวล่าสุด"
        sections.append(
            f"[{item['symbol']}] ราคา ${item['price']:.2f} | ลดลง {item['drawdown']:.2f}% | RSI {item['rsi']:.1f}\n"
            f"  ข่าวล่าสุด:\n  - {news_text}"
        )

    prompt = (
        "คุณเป็นนักวิเคราะห์หุ้นเมกา ช่วยทำ 2 อย่างนี้เป็นภาษาไทยสำหรับหุ้นแต่ละตัวด้านล่าง:\n"
        "1. แปลและสรุปข่าวล่าสุดเป็นภาษาไทยสั้นๆ (1-2 บรรทัด)\n"
        "2. ประเมินว่าน่าซื้อเก็งกำไรระยะสั้น/เก็บของถูกหรือไม่ ถ้าตัวไหนน่าสนใจมากให้ใส่คำว่า [⭐ น่าเก็งกำไร] นำหน้า พร้อมบอกเหตุผลสั้นๆ\n\n"
        "ตอบกลับโดยขึ้นต้นแต่ละตัวด้วยรูปแบบ `SYMBOL | ข้อความสรุป` เท่านั้น (1 บรรทัดต่อ 1 หุ้น)\n\n"
        + "\n\n".join(sections)
    )

    last_err = "เรียก Gemini ไม่สำเร็จ"
    for model_name in models[:5]:  # ลองสลับโมเดลสูงสุด 5 ตัวหากตัวแรกไม่ว่าง (503/429)
        url = f"https://generativelanguage.googleapis.com/v1beta/{model_name}:generateContent?key={GEMINI_API_KEY}"
        payload = {"contents": [{"parts": [{"text": prompt}]}]}

        try:
            resp = requests.post(url, json=payload, timeout=30)
            if resp.status_code in (400, 404, 429, 503):
                last_err = f"Gemini ไม่ว่างชั่วคราว (HTTP {resp.status_code})"
                time.sleep(2)
                continue
            resp.raise_for_status()
            text = resp.json()["candidates"][0]["content"]["parts"][0]["text"].strip()

            results = {}
            for line in text.splitlines():
                line = line.strip()
                if not line:
                    continue
                sep = "|" if "|" in line else (":" if ":" in line else None)
                if sep:
                    sym, desc = line.split(sep, 1)
                    sym = sym.strip().strip("*`[]-• ")
                    if sym in {it["symbol"] for it in items}:
                        is_pick = "⭐" in desc or "น่าเก็งกำไร" in desc
                        results[sym] = {"summary": desc.strip(), "is_pick": is_pick}
            return results, ""
        except Exception:
            last_err = f"Gemini ไม่ว่างชั่วคราว (HTTP {getattr(resp, 'status_code', 'Error')})"
            time.sleep(2)

    return {}, last_err


def send_discord_alert(alerts: list[dict], total_scanned: int) -> None:
    """ส่งข้อความแจ้งเตือนเข้า Discord"""
    if not DISCORD_WEBHOOK_URL:
        print("ไม่พบ DISCORD_WEBHOOK_URL")
        return

    bkk_time = datetime.now(timezone(timedelta(hours=7))).strftime("%d/%m/%Y %H:%M น.")

    if not alerts:
        msg = f"✅ สแกนหุ้น {total_scanned} ตัวแล้ว ({bkk_time}) — ยังไม่พบตัวที่เข้าเกณฑ์"
        print(msg)
        requests.post(DISCORD_WEBHOOK_URL, json={"username": "US Stock AI Screener", "content": msg}, timeout=15)
        return

    embeds = []
    for item in alerts[:10]:
        title_prefix = "⭐ [น่าเก็งกำไร] " if item.get("is_pick") else "📉 "
        color = 3066993 if item.get("is_pick") else 15105570  # สีเขียวสำหรับตัวเด่น, สีส้มสำหรับตัวทั่วไป
        embeds.append({
            "title": f"{title_prefix}{item['symbol']} เข้าเกณฑ์ของดีราคาถูก!",
            "color": color,
            "fields": [
                {"name": "ราคาปัจจุบัน", "value": f"${item['price']:,.2f}", "inline": True},
                {"name": "จากจุดสูงสุด 1 ปี", "value": f"{item['drawdown']:.2f}%", "inline": True},
                {"name": "RSI (14)", "value": f"{item['rsi']:.1f}", "inline": True},
                {"name": "🤖 AI แปลข่าว & วิเคราะห์", "value": item["ai_summary"][:1000], "inline": False},
            ],
            "footer": {"text": f"สแกนจาก {total_scanned} ตัว • {bkk_time}"}
        })

    payload = {
        "username": "US Stock AI Screener",
        "content": f"🔍 **สแกน S&P 500 + NASDAQ 100 ({total_scanned} ตัว) พบตัวน่าสนใจ {len(alerts)} รายการ**",
        "embeds": embeds
    }

    resp = requests.post(DISCORD_WEBHOOK_URL, json=payload, timeout=15)
    resp.raise_for_status()
    print(f"ส่งแจ้งเตือนเข้า Discord สำเร็จ ({len(alerts)} รายการ)")


def main():
    tickers = get_all_tickers()
    print(f"กำลังสแกนหุ้นทั้งหมด {len(tickers)} ตัว...")

    data = yf.download(tickers, period="1y", group_by="ticker", threads=True, progress=False)
    candidates = []

    for symbol in tickers:
        try:
            df = data[symbol] if len(tickers) > 1 else data
            df = df.dropna(subset=["Close", "High"])
            if df.empty or len(df) < 20:
                continue

            current_price = float(df["Close"].iloc[-1])
            high_52w = float(df["High"].max())
            drawdown = ((current_price - high_52w) / high_52w) * 100.0
            rsi = calculate_rsi(df["Close"])

            if drawdown <= DRAWDOWN_THRESHOLD and rsi <= RSI_THRESHOLD:
                candidates.append({
                    "symbol": symbol,
                    "price": current_price,
                    "drawdown": drawdown,
                    "rsi": rsi,
                })
        except Exception:
            continue

    # เรียงตาม RSI ต่ำสุด (ขายมากเกินไปสุด) แล้วคัดมาไม่เกิน MAX_ALERTS ตัว
    candidates.sort(key=lambda x: x["rsi"])
    top_picks = candidates[:MAX_ALERTS]

    # ดึงข่าวเฉพาะตัวที่ผ่านเกณฑ์
    for item in top_picks:
        try:
            raw_news = yf.Ticker(item["symbol"]).news or []
            news_titles = []
            for n in raw_news:
                title = n.get("title") or n.get("content", {}).get("title")
                if title:
                    news_titles.append(title)
            item["news"] = news_titles
        except Exception:
            item["news"] = []

    if top_picks:
        ai_results, ai_err = analyze_batch_with_gemini(top_picks)
        for item in top_picks:
            res = ai_results.get(item["symbol"])
            if res:
                item["ai_summary"] = res["summary"]
                item["is_pick"] = res["is_pick"]
            else:
                fallback_news = "\n".join([f"• {t}" for t in item["news"][:2]]) if item["news"] else "ไม่มีข่าวล่าสุด"
                err_note = f"⚠️ ({ai_err})\n" if ai_err else ""
                item["ai_summary"] = f"{err_note}📰 ข่าวล่าสุด:\n{fallback_news}"
                item["is_pick"] = False

    send_discord_alert(top_picks, len(tickers))


if __name__ == "__main__":
    main()

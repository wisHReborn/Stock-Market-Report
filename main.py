import os
import json
import time
import random
import requests
import pandas as pd
import yfinance as yf
from datetime import datetime, timezone, timedelta
from urllib.parse import urlparse

# ==========================================
# 1. โหลดพอร์ตส่วนตัว (จาก Supabase หรือ portfolio.json)
# ==========================================
SUPABASE_URL = os.environ.get("SUPABASE_URL", "").strip()
SUPABASE_KEY = os.environ.get("SUPABASE_KEY", "").strip()


def load_portfolio() -> dict:
    if SUPABASE_URL and SUPABASE_KEY:
        try:
            url = f"{SUPABASE_URL}/rest/v1/portfolio?select=*"
            headers = {"apikey": SUPABASE_KEY, "Authorization": f"Bearer {SUPABASE_KEY}"}
            resp = requests.get(url, headers=headers, timeout=15)
            if resp.ok:
                rows = resp.json()
                return {
                    r["symbol"]: {"cost": float(r["cost"]), "tp_pct": float(r["tp_pct"]), "sl_pct": float(r["sl_pct"])}
                    for r in rows if r.get("symbol")
                }
        except Exception as e:
            print(f"โหลดพอร์ตจาก Supabase ไม่สำเร็จ: {e}")

    try:
        with open("portfolio.json", "r", encoding="utf-8") as f:
            data = json.load(f)
        return {k: v for k, v in data.items() if not k.startswith("_") and isinstance(v, dict)}
    except Exception:
        return {}

MY_PORTFOLIO = load_portfolio()

# ==========================================
# 2. ตั้งค่าเกณฑ์คัดกรอง "น่าซื้อ" และ "น่าขายทำกำไร"
# ==========================================
BUY_DRAWDOWN_THRESHOLD = -15.0  # ราคาลดลงจากจุดสูงสุด 1 ปี เกิน 15%
BUY_RSI_THRESHOLD = 42.0        # RSI ต่ำกว่า 42
SELL_RSI_THRESHOLD = 70.0       # RSI สูงกว่า 70 (เข้าเขตซื้อมากเกินไป)
SELL_NEAR_HIGH_PCT = -2.0       # ราคาอยู่ใกล้จุดสูงสุด 1 ปี (ไม่เกิน 2%)

MAX_BUY_ALERTS = 6
MAX_SELL_ALERTS = 3

DISCORD_WEBHOOK_URL = os.environ.get("DISCORD_WEBHOOK_URL", "").strip()
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "").strip()

BUFFETT_QUOTES = [
    "Rule No. 1: Never lose money. Rule No. 2: Never forget Rule No. 1. (กฎข้อที่ 1: อย่าขาดทุน / กฎข้อที่ 2: อย่าลืมกฎข้อที่ 1)",
    "Be fearful when others are greedy, and greedy only when others are fearful. (จงกลัวเมื่อคนอื่นโลภ และจงโลภเมื่อคนอื่นกลัว)",
    "Price is what you pay. Value is what you get. (ราคาคือสิ่งที่คุณจ่าย แต่มูลค่าคือสิ่งที่คุณได้รับ)",
    "If you aren't willing to own a stock for 10 years, don't even think about owning it for 10 minutes. (ถ้าไม่คิดจะถือหุ้นตัวนั้นนาน 10 ปี ก็อย่าคิดจะถือมันแม้แต่ 10 นาที)",
    "Only when the tide goes out do you discover who's been swimming naked. (ต่อเมื่อน้ำลดเท่านั้น คุณถึงจะรู้ว่าใครแก้ผ้าว่ายน้ำอยู่)",
    "The stock market is a device for transferring money from the impatient to the patient. (ตลาดหุ้นคือเครื่องมือย้ายเงินจากคนใจร้อน ไปสู่คนใจเย็น)",
    "It's far better to buy a wonderful company at a fair price than a fair company at a wonderful price. (ซื้อบริษัทที่ยอดเยี่ยมในราคายุติธรรม ดีกว่าซื้อบริษัทธรรมดาในราคาถูกแสนถูก)",
    "Risk comes from not knowing what you're doing. (ความเสี่ยงเกิดจากการที่คุณไม่รู้ว่าตัวเองกำลังทำอะไรอยู่)",
    "Someone's sitting in the shade today because someone planted a tree a long time ago. (วันนี้มีคนได้นั่งพักใต้ร่มไม้ เพราะมีคนปลูกต้นไม้นั้นไว้เมื่อนานมาแล้ว)",
    "Opportunities come infrequently. When it rains gold, put out the bucket, not the thimble. (โอกาสดีๆ ไม่ได้มาบ่อย เมื่อฝนตกเป็นทอง จงเอาถังมารอง อย่าเอาแค่ช้อน)",
]


def get_all_tickers() -> list[str]:
    """ดึงรายชื่อหุ้น S&P 500, NASDAQ, Dow Jones, Russell 2000 (ETF), หุ้นไทย SET, ฮ่องกง และคริปโต"""
    tickers = {
        # ดัชนี & ETFs สหรัฐฯ & ทั่วโลก (Global + Regional + Commodities)
        "^GSPC", "^DJI", "VOO", "QQQ", "DIA", "IWM", "SCHD", "SMH", "SOXX", "XLE", "XLF", "GLD",
        "VT", "VXUS", "EEM", "VGK", "EWJ", "MCHI", "INDA", "EWY", "EWT", "VNM", "SLV", "USO", "TLT",
        # หุ้นเด่น NASDAQ / US & หุ้นเติบโตยอดนิยม
        "AAPL", "MSFT", "NVDA", "GOOGL", "AMZN", "META", "TSLA", "AVGO", "COST", "NFLX", "AMD", "PLTR",
        "ARM", "SMCI", "SNOW", "CRWD", "PANW", "SHOP", "COIN", "MSTR", "HOOD", "SOFI", "RIVN", "NIO",
        "BABA", "PDD", "JD", "BIDU", "SE", "GRAB", "ASML", "NVO", "MC.PA", "SAP", "TSM",
        # หุ้นยักษ์ใหญ่เอเชีย
        "7203.T", "6758.T", "9984.T", "1211.HK",
        # หุ้นไทย (SET50 ตัวท็อป)
        "PTT.BK", "AOT.BK", "DELTA.BK", "ADVANC.BK", "BDMS.BK", "CPALL.BK",
        "SCB.BK", "KBANK.BK", "BBL.BK", "GULF.BK", "PTTEP.BK", "TRUE.BK",
        "CPN.BK", "CRC.BK", "OR.BK", "TOP.BK", "IVL.BK", "SCC.BK",
        "TISCO.BK", "KTB.BK", "TTB.BK", "BH.BK", "BEM.BK", "BTS.BK", "MINT.BK", "OSP.BK", "CBG.BK",
        "BANPU.BK", "EGCO.BK", "RATCH.BK", "GPSC.BK", "BGRIM.BK", "HMPRO.BK", "COM7.BK", "TIDLOR.BK",
        "AWC.BK", "LH.BK", "TU.BK", "KCE.BK", "HANA.BK", "SAWAD.BK", "MTC.BK",
        # หุ้นฮ่องกง / จีน
        "0700.HK", "9988.HK", "3690.HK", "1810.HK",
        # คริปโต
        "BTC-USD", "ETH-USD", "SOL-USD", "BNB-USD", "XRP-USD",
    }
    tickers.update(MY_PORTFOLIO.keys())

    try:
        df_sp = pd.read_csv("https://raw.githubusercontent.com/datasets/s-and-p-500-companies/main/data/constituents.csv")
        for sym in df_sp["Symbol"].tolist():
            tickers.add(str(sym).replace(".", "-"))
    except Exception as e:
        print(f"ดึงรายชื่อ S&P 500 ไม่สำเร็จ: {e}")

    # ดึงรายชื่อหุ้น NASDAQ เพิ่มเติมอีก 400 ตัวจาก GitHub Datasets (เสถียร ไม่โดนบล็อก)
    try:
        df_nq = pd.read_csv("https://raw.githubusercontent.com/datasets/nasdaq-listings/main/data/nasdaq-listed.csv")
        added = 0
        for sym in df_nq["Symbol"].tolist():
            s = str(sym).strip()
            if s.isalpha() and len(s) <= 4 and s not in tickers:
                tickers.add(s)
                added += 1
                if added >= 400:
                    break
    except Exception as e:
        print(f"ดึงรายชื่อ NASDAQ เพิ่มเติมไม่สำเร็จ: {e}")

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


def format_market_cap(mcap: float | None) -> str:
    """แปลง Market Cap ให้อ่านง่าย (B / T)"""
    if not mcap:
        return "N/A"
    if mcap >= 1e12:
        return f"${mcap / 1e12:.2f}T"
    if mcap >= 1e9:
        return f"${mcap / 1e9:.1f}B"
    return f"${mcap / 1e6:.0f}M"


def enrich_fundamentals_and_news(items: list[dict]) -> None:
    """ดึงข้อมูลพื้นฐาน (P/E, Market Cap, ROE, D/E, FCF), โลโก้ และข่าวล่าสุด"""
    for item in items:
        try:
            t = yf.Ticker(item["symbol"])
            info = t.info or {}
            item["pe"] = info.get("trailingPE") or info.get("forwardPE")
            item["mcap"] = info.get("marketCap")
            item["roe"] = info.get("returnOnEquity")       # เช่น 0.25 = 25%
            item["de"] = info.get("debtToEquity")          # yfinance คืนค่าเป็น % เช่น 45.0 = 0.45x
            item["fcf"] = info.get("freeCashflow")
            item["rev_growth"] = info.get("revenueGrowth")

            website = info.get("website", "")
            domain = urlparse(website).netloc if website else ""
            item["logo_url"] = f"https://www.google.com/s2/favicons?domain={domain}&sz=64" if domain else None

            raw_news = t.news or []
            news_titles = []
            for n in raw_news:
                title = n.get("title") or n.get("content", {}).get("title")
                if title:
                    news_titles.append(title)
            item["news"] = news_titles
        except Exception:
            item["pe"] = None
            item["mcap"] = None
            item["roe"] = None
            item["de"] = None
            item["fcf"] = None
            item["rev_growth"] = None
            item["logo_url"] = None
            item["news"] = []


def calc_buffett_score(item: dict) -> int:
    """ให้คะแนนความแข็งแกร่งตามเกณฑ์ วอร์เรน บัฟเฟตต์ (เต็ม 5)"""
    score = 0
    if item.get("roe") is not None and item["roe"] >= 0.15:
        score += 1
    if item.get("de") is not None and item["de"] <= 100:  # D/E <= 1.0x
        score += 1
    if item.get("fcf") is not None and item["fcf"] > 0:
        score += 1
    if item.get("pe") is not None and 0 < item["pe"] <= 25:
        score += 1
    if item.get("drawdown", 0) <= -15.0:
        score += 1
    return score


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
        stable_flash = [c for c in candidates if "flash" in c.lower() and "exp" not in c.lower() and "preview" not in c.lower()]
        other_flash = [c for c in candidates if "flash" in c.lower() and c not in stable_flash]
        others = [c for c in candidates if c not in stable_flash and c not in other_flash]
        return stable_flash + other_flash + others
    except Exception:
        return []


def analyze_batch_with_gemini(items: list[dict], mode: str) -> tuple[dict[str, dict], str]:
    """ส่งข้อมูลให้ Gemini AI แปลข่าวและวิเคราะห์จังหวะซื้อ/ขายเป็นภาษาไทย"""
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
        pe_str = f"{item['pe']:.1f}" if item.get("pe") else "N/A"
        roe_str = f"{item['roe'] * 100:.1f}%" if item.get("roe") is not None else "N/A"
        de_str = f"{item['de'] / 100:.2f}x" if item.get("de") is not None else "N/A"
        rev_str = f"{item['rev_growth'] * 100:+.1f}%" if item.get("rev_growth") is not None else "N/A"
        sections.append(
            f"[{item['symbol']}] ราคา ${item['price']:.2f} | จาก High {item['drawdown']:.2f}% | RSI {item['rsi']:.1f} | "
            f"ห่าง SMA200 {item['sma200_pct']:+.1f}% | P/E {pe_str} | ROE {roe_str} | D/E {de_str} | RevGrowth {rev_str}\n"
            f"  ข่าวล่าสุด:\n  - {news_text}"
        )

    if mode == "buy":
        instruction = (
            "คุณคือ 'วอร์เรน บัฟเฟตต์ (Warren Buffett)' ช่วยวิเคราะห์หุ้นราคาถูกด้านล่างเป็นภาษาไทย:\n"
            "1. แปลและสรุปข่าวล่าสุดสั้นๆ (1-2 บรรทัด)\n"
            "2. ประเมินความได้เปรียบคู่แข่ง (Economic Moat) และดูว่าข่าวร้ายที่ทำให้ราคาตกเป็นแค่ 'ปัญหาชั่วคราว (น่าซื้อ)' หรือ 'พื้นฐานพัง'\n"
            "ตัวไหนเข้าตำราของดีราคาถูกที่สุด ให้ใส่คำว่า [💎 ปู่วอร์เรนแนะนำ] นำหน้า พร้อมเหตุผลสั้นๆ\n"
        )
    else:
        instruction = (
            "คุณเป็นนักวิเคราะห์หุ้น ช่วยวิเคราะห์หุ้น 'ขาขึ้นตึงตัว/น่าขายทำกำไร' ด้านล่างเป็นภาษาไทย:\n"
            "1. แปลและสรุปข่าวล่าสุดสั้นๆ (1-2 บรรทัด)\n"
            "2. ประเมินว่าควรแบ่งขายทำกำไรหรือถือต่อ (ดู RSI ที่สูงและใกล้จุดสูงสุด) "
            "ตัวไหนควรระวังย่อตัวให้ใส่คำว่า [💰 น่าแบ่งขาย] นำหน้า พร้อมเหตุผล\n"
        )

    prompt = (
        instruction
        + "ตอบกลับโดยขึ้นต้นแต่ละตัวด้วยรูปแบบ `SYMBOL | ข้อความสรุป` เท่านั้น (1 บรรทัดต่อ 1 หุ้น)\n\n"
        + "\n\n".join(sections)
    )

    last_err = "เรียก Gemini ไม่สำเร็จ"
    for model_name in models[:5]:
        url = f"https://generativelanguage.googleapis.com/v1beta/{model_name}:generateContent?key={GEMINI_API_KEY}"
        payload = {"contents": [{"parts": [{"text": prompt}]}]}

        resp = None
        try:
            resp = requests.post(url, json=payload, timeout=45)
            if resp.status_code in (400, 404, 429, 503):
                last_err = f"Gemini ไม่ว่างชั่วคราว (HTTP {resp.status_code})"
                time.sleep(2)
                continue
            resp.raise_for_status()
            text = resp.json()["candidates"][0]["content"]["parts"][0]["text"].strip()

            results = {}
            valid_symbols = {it["symbol"] for it in items}
            for line in text.splitlines():
                line = line.strip()
                if not line:
                    continue
                sep = "|" if "|" in line else (":" if ":" in line else None)
                if sep:
                    sym_part, desc = line.split(sep, 1)
                    tokens = sym_part.replace("[", " ").replace("]", " ").replace("*", " ").replace("`", " ").split()
                    matched = next((t for t in tokens if t in valid_symbols), None)
                    if matched:
                        is_pick = any(tag in desc for tag in ("💎", "ปู่วอร์เรน", "⭐", "น่าซื้อ", "💰", "น่าแบ่งขาย"))
                        results[matched] = {"summary": desc.strip(), "is_pick": is_pick}
            return results, ""
        except Exception:
            last_err = f"Gemini ไม่ว่างชั่วคราว (HTTP {getattr(resp, 'status_code', 'Error')})"
            time.sleep(2)

    return {}, last_err


def post_discord(content: str, embeds: list[dict] | None = None) -> None:
    """ส่งข้อความเข้า Discord"""
    if not DISCORD_WEBHOOK_URL:
        print(content)
        return
    if len(content) > 1950:
        content = content[:1945] + "\n..."
    payload = {"username": "US Stock AI Screener", "content": content}
    if embeds:
        payload["embeds"] = embeds[:10]

    for attempt in range(3):
        resp = requests.post(DISCORD_WEBHOOK_URL, json=payload, timeout=15)
        if resp.status_code == 429:
            wait = float(resp.json().get("retry_after", 3))
            time.sleep(wait + 0.5)
            continue
        if not resp.ok:
            print(f"Discord Error {resp.status_code}: {resp.text}")
        resp.raise_for_status()
        time.sleep(1.5)
        return


def main():
    tickers = get_all_tickers()
    print(f"กำลังสแกนหุ้นทั้งหมด {len(tickers)} ตัว...")
    bkk_time = datetime.now(timezone(timedelta(hours=7))).strftime("%d/%m/%Y %H:%M น.")

    data = yf.download(tickers, period="1y", group_by="ticker", threads=True, progress=False)
    buy_candidates = []
    sell_candidates = []
    portfolio_alerts = []

    for symbol in tickers:
        try:
            df = data[symbol] if len(tickers) > 1 else data
            df = df.dropna(subset=["Close", "High", "Volume"])
            if df.empty or len(df) < 30:
                continue

            current_price = float(df["Close"].iloc[-1])
            high_52w = float(df["High"].max())
            drawdown = ((current_price - high_52w) / high_52w) * 100.0
            rsi = calculate_rsi(df["Close"])

            # คำนวณ SMA 200 (ถ้าข้อมูลไม่ถึง 200 วัน ใช้เท่าที่มี)
            sma_window = min(200, len(df))
            sma200 = float(df["Close"].rolling(window=sma_window).mean().iloc[-1])
            sma200_pct = ((current_price - sma200) / sma200) * 100.0

            # คำนวณ Volume Spike เทียบค่าเฉลี่ย 20 วัน
            avg_vol = float(df["Volume"].rolling(window=20).mean().iloc[-1])
            cur_vol = float(df["Volume"].iloc[-1])
            vol_ratio = (cur_vol / avg_vol) if avg_vol > 0 else 1.0

            # 1. เช็คพอร์ตส่วนตัว
            if symbol in MY_PORTFOLIO:
                cfg = MY_PORTFOLIO[symbol]
                pnl_pct = ((current_price - cfg["cost"]) / cfg["cost"]) * 100.0
                if pnl_pct >= cfg["tp_pct"]:
                    portfolio_alerts.append(f"💰 **{symbol}** กำไร **+{pnl_pct:.1f}%** (ราคา ${current_price:,.2f} / ทุน ${cfg['cost']:,.2f}) — ถึงเป้า Take Profit แล้ว!")
                elif pnl_pct <= cfg["sl_pct"]:
                    portfolio_alerts.append(f"🚨 **{symbol}** ขาดทุน **{pnl_pct:.1f}%** (ราคา ${current_price:,.2f} / ทุน ${cfg['cost']:,.2f}) — หลุดจุด Stop Loss!")

            # 2. คัดหุ้นฝั่ง "น่าซื้อ" (ลงลึก + RSI ต่ำ + ตัดหุ้นปั่นราคาต่ำกว่า $5 ออก)
            is_thai_or_crypto = symbol.endswith(".BK") or "-USD" in symbol
            if drawdown <= BUY_DRAWDOWN_THRESHOLD and rsi <= BUY_RSI_THRESHOLD and (is_thai_or_crypto or current_price >= 5.0):
                buy_candidates.append({
                    "symbol": symbol,
                    "price": current_price,
                    "drawdown": drawdown,
                    "rsi": rsi,
                    "sma200_pct": sma200_pct,
                    "vol_ratio": vol_ratio,
                })

            # 3. คัดหุ้นฝั่ง "น่าขายทำกำไร" (RSI สูง + ใกล้จุดสูงสุด)
            if rsi >= SELL_RSI_THRESHOLD and drawdown >= SELL_NEAR_HIGH_PCT:
                sell_candidates.append({
                    "symbol": symbol,
                    "price": current_price,
                    "drawdown": drawdown,
                    "rsi": rsi,
                    "sma200_pct": sma200_pct,
                    "vol_ratio": vol_ratio,
                })
        except Exception:
            continue

    # ส่งแจ้งเตือนพอร์ตส่วนตัว (ถ้ามี)
    if portfolio_alerts:
        post_discord("📌 **แจ้งเตือนพอร์ตส่วนตัว (My Portfolio)**\n" + "\n".join(portfolio_alerts))

    # เรียงตาม RSI ต่ำสุด แล้วดึงข้อมูลพื้นฐานมาคัดกรองก่อนค่อยตัด Top MAX_BUY_ALERTS
    buy_candidates.sort(key=lambda x: x["rsi"])
    top_buys_pool = buy_candidates[:20]

    sell_candidates.sort(key=lambda x: x["rsi"], reverse=True)
    top_sells = sell_candidates[:MAX_SELL_ALERTS]

    # ดึง P/E, Market Cap และข่าวเฉพาะตัวที่ผ่านเกณฑ์
    enrich_fundamentals_and_news(top_buys_pool)
    enrich_fundamentals_and_news(top_sells)

    # ตัดหุ้นรายตัวที่ขาดทุน (P/E <= 0) หรือพื้นฐานอ่อนแอ (ROE < 10% หรือ FCF ติดลบ) ออกจากฝั่งน่าซื้อ
    etf_or_index = {
        "VOO", "QQQ", "DIA", "IWM", "SCHD", "SMH", "SOXX", "XLE", "XLF", "GLD",
        "VT", "VXUS", "EEM", "VGK", "EWJ", "MCHI", "INDA", "EWY", "EWT", "VNM", "SLV", "USO", "TLT",
    }
    filtered_buys = []
    for item in top_buys_pool:
        is_special = item["symbol"].startswith("^") or "-USD" in item["symbol"] or item["symbol"] in etf_or_index
        if is_special:
            item["buffett_score"] = 5
            filtered_buys.append(item)
            continue
        min_mcap = 1e10 if item["symbol"].endswith(".BK") else 2e9
        mcap_ok = item.get("mcap") is not None and item["mcap"] >= min_mcap
        pe_ok = item.get("pe") is not None and item["pe"] > 0
        roe_ok = item.get("roe") is not None and item["roe"] >= 0.10
        fcf_ok = item.get("fcf") is None or item["fcf"] > 0
        rev_ok = item.get("rev_growth") is None or item["rev_growth"] >= -0.10
        if mcap_ok and pe_ok and roe_ok and fcf_ok and rev_ok:
            item["buffett_score"] = calc_buffett_score(item)
            filtered_buys.append(item)
    filtered_buys.sort(key=lambda x: (-x.get("buffett_score", 0), x["rsi"]))
    top_buys = filtered_buys[:MAX_BUY_ALERTS]

    # ส่งฝั่ง "น่าซื้อ"
    if top_buys:
        ai_res, ai_err = analyze_batch_with_gemini(top_buys, mode="buy")
        embeds = []
        for item in top_buys:
            res = ai_res.get(item["symbol"])
            is_pick = res["is_pick"] if res else False
            if res:
                summary = res["summary"]
            else:
                fallback = "\n".join([f"• {t}" for t in item["news"][:2]]) if item["news"] else "ไม่มีข่าวล่าสุด"
                summary = f"{f'⚠️ ({ai_err})' + chr(10) if ai_err else ''}📰 ข่าวล่าสุด:\n{fallback}"
            item["ai_summary"] = summary

            vol_tag = f"🔥 {item['vol_ratio']:.1f}x" if item["vol_ratio"] >= 1.8 else f"{item['vol_ratio']:.1f}x"
            pe_str = f"{item['pe']:.1f}" if item.get("pe") else "N/A"
            roe_str = f"{item['roe'] * 100:.1f}%" if item.get("roe") is not None else "N/A"
            de_str = f"{item['de'] / 100:.2f}x" if item.get("de") is not None else "N/A"
            b_score = item.get("buffett_score", 0)

            embed = {
                "title": f"{'💎 [ปู่วอร์เรนแนะนำ] ' if is_pick else '📉 '}{item['symbol']} — Buffett Score: {b_score}/5",
                "color": 3066993 if is_pick else 15105570,
                "fields": [
                    {"name": "ราคาปัจจุบัน", "value": f"${item['price']:,.2f}", "inline": True},
                    {"name": "จาก High 1 ปี", "value": f"{item['drawdown']:.2f}%", "inline": True},
                    {"name": "RSI (14)", "value": f"{item['rsi']:.1f}", "inline": True},
                    {"name": "เทียบ SMA200", "value": f"{item['sma200_pct']:+.1f}%", "inline": True},
                    {"name": "P/E | ROE", "value": f"{pe_str} | {roe_str}", "inline": True},
                    {"name": "หนี้ D/E | Vol", "value": f"{de_str} | {vol_tag}", "inline": True},
                    {"name": "👴 ปู่วอร์เรนวิเคราะห์", "value": summary[:1000], "inline": False},
                ],
                "footer": {"text": f"สแกนจาก {len(tickers)} ตัว • {bkk_time}"}
            }
            if item.get("logo_url"):
                embed["thumbnail"] = {"url": item["logo_url"]}
            embeds.append(embed)
        post_discord(f"🟢 **ฝั่งน่าซื้อ: พบ {len(buy_candidates)} ตัวลงลึกน่าจับตา (คัด Top {len(top_buys)} มาวิเคราะห์)**", embeds)

        extra_buys = buy_candidates[MAX_BUY_ALERTS:25]
        if extra_buys:
            lines = [f"• **{x['symbol']}** | ${x['price']:,.2f} | จาก High {x['drawdown']:.1f}% | RSI {x['rsi']:.1f}" for x in extra_buys]
            post_discord(f"📋 **รายชื่อน่าซื้อเพิ่มเติม (อันดับ {MAX_BUY_ALERTS + 1}–{MAX_BUY_ALERTS + len(extra_buys)}):**\n" + "\n".join(lines))

        if top_sells:
            post_discord("────────────────────────────")

    # ส่งฝั่ง "น่าขายทำกำไร"
    if top_sells:
        ai_res, ai_err = analyze_batch_with_gemini(top_sells, mode="sell")
        embeds = []
        for item in top_sells:
            res = ai_res.get(item["symbol"])
            is_pick = res["is_pick"] if res else False
            if res:
                summary = res["summary"]
            else:
                fallback = "\n".join([f"• {t}" for t in item["news"][:2]]) if item["news"] else "ไม่มีข่าวล่าสุด"
                summary = f"{f'⚠️ ({ai_err})' + chr(10) if ai_err else ''}📰 ข่าวล่าสุด:\n{fallback}"

            embed = {
                "title": f"{'💰 [น่าแบ่งขาย] ' if is_pick else '📈 '}{item['symbol']} — โซนทำกำไร (Overbought)",
                "color": 10181046 if is_pick else 15844367,
                "fields": [
                    {"name": "ราคาปัจจุบัน", "value": f"${item['price']:,.2f}", "inline": True},
                    {"name": "จาก High 1 ปี", "value": f"{item['drawdown']:.2f}%", "inline": True},
                    {"name": "RSI (14)", "value": f"{item['rsi']:.1f}", "inline": True},
                    {"name": "🤖 AI แปลข่าว & วิเคราะห์", "value": summary[:1000], "inline": False},
                ],
                "footer": {"text": f"สแกนจาก {len(tickers)} ตัว • {bkk_time}"}
            }
            if item.get("logo_url"):
                embed["thumbnail"] = {"url": item["logo_url"]}
            embeds.append(embed)
        post_discord(f"🟣 **ฝั่งน่าขายทำกำไร: พบ {len(sell_candidates)} ตัวขึ้นแรงตึงตัว (คัด Top {len(top_sells)} มาวิเคราะห์)**", embeds)

        extra_sells = sell_candidates[MAX_SELL_ALERTS:20]
        if extra_sells:
            lines = [f"• **{x['symbol']}** | ${x['price']:,.2f} | จาก High {x['drawdown']:.1f}% | RSI {x['rsi']:.1f}" for x in extra_sells]
            post_discord(f"📋 **รายชื่อโซนทำกำไรเพิ่มเติม (อันดับ {MAX_SELL_ALERTS + 1}–{MAX_SELL_ALERTS + len(extra_sells)}):**\n" + "\n".join(lines))

    # บันทึกผลสแกนทั้งหมดลง docs/latest_scan.json เพื่อให้หน้าเว็บแสดงครบทุกตัว
    try:
        os.makedirs("docs", exist_ok=True)
        scan_payload = {
            "updated_at": bkk_time,
            "total_scanned": len(tickers),
            "buys": buy_candidates,
            "sells": sell_candidates,
            "top_buys_ai": [
                {
                    "symbol": x["symbol"],
                    "price": x["price"],
                    "drawdown": x["drawdown"],
                    "rsi": x["rsi"],
                    "buffett_score": x.get("buffett_score", 0),
                    "ai_summary": x.get("ai_summary", ""),
                }
                for x in top_buys
            ],
        }
        with open("docs/latest_scan.json", "w", encoding="utf-8") as f:
            json.dump(scan_payload, f, ensure_ascii=False, indent=2)
    except Exception as e:
        print(f"บันทึก latest_scan.json ไม่สำเร็จ: {e}")

    if not top_buys and not top_sells and not portfolio_alerts:
        post_discord(f"✅ สแกนหุ้น {len(tickers)} ตัวแล้ว ({bkk_time}) — ยังไม่พบตัวที่เข้าเกณฑ์ซื้อหรือขาย")
    else:
        quote = random.choice(BUFFETT_QUOTES)
        post_discord(
            f"🏁 **จบการสแกนรอบ {bkk_time}** | ฝั่งน่าซื้อ {len(buy_candidates)} ตัว • ฝั่งน่าขาย {len(sell_candidates)} ตัว\n"
            f"💡 *\"{quote}\"*\n"
            f"━━━━━━━━━━━━━━━━━━━━"
        )


if __name__ == "__main__":
    main()

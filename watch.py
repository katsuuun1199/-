import os
import re
import time
import json
import requests
from datetime import datetime, timedelta
from deep_translator import GoogleTranslator, MyMemoryTranslator
from playwright.sync_api import sync_playwright

DOMAIN = "https://withhive.com"
TOP_URL = DOMAIN + "/"
TARGET_URL = DOMAIN + "/notice/game/32"
WEBHOOK_URL = os.environ["WEBHOOK_URL"]
DATA_FILE = "last_notices.json"
TARGET_KEYWORDS = ["maintenance", "patch notes"]

def is_target_notice(title):
    return any(kw in title.lower() for kw in TARGET_KEYWORDS)

def parse_dt(date_part, time_part, ampm_part, base_year):
    hour, minute = map(int, time_part.split(":"))
    if ampm_part:
        ap = ampm_part.lower().replace(".", "").strip()
        if ap == "pm" and hour != 12:
            hour += 12
        elif ap == "am" and hour == 12:
            hour = 0
    date_clean = re.sub(r"\s+", " ", re.sub(r"[.,]", "", date_part)).strip()
    if "/" in date_clean:
        p = date_clean.split("/")
        return datetime(int(p[2]) if len(p) > 2 else base_year, int(p[0]), int(p[1]), hour, minute)
    for fmt in ("%b %d %Y", "%B %d %Y"):
        try:
            return datetime.strptime(f"{date_clean} {base_year}", fmt).replace(hour=hour, minute=minute)
        except ValueError:
            continue
    raise ValueError("Unsupported date")

def convert_pst_to_jst(text):
    cy = datetime.now().year
    dash = r"[-~～–—－]"
    d_pat = r"(?:\d{1,2}/\d{1,2}(?:/\d{2,4})?|[A-Za-z]{3,9}\.?\s+\d{1,2},?)"
    t_pat = r"(\d{1,2}:\d{2})\s*(am|pm|a\.m\.|p\.m\.)?"
    tz_pat = r"\(?\s*(PST|PDT)\s*\)?"

    def rep_two(m):
        d1, t1, ap1, d2, t2, ap2, tz = m.groups()
        off = 17 if tz.upper() == "PST" else 16
        try:
            dt1 = parse_dt(d1, t1, ap1, cy)
            dt2 = parse_dt(d2, t2, ap2, cy)
            if dt2 < dt1:
                dt2 = dt2.replace(year=dt1.year + 1)
            j1, j2 = dt1 + timedelta(hours=off), dt2 + timedelta(hours=off)
            return f"【日本時間: {j1.strftime('%m/%d %H:%M')} ~ {j2.strftime('%m/%d %H:%M')} JST】（元: {m.group(0)}）"
        except Exception:
            return m.group(0)

    text = re.sub(rf"({d_pat})\s*{t_pat}\s*{dash}\s*({d_pat})\s*{t_pat}\s*{tz_pat}", rep_two, text, flags=re.IGNORECASE)

    def rep_one(m):
        d1, t1, ap1, t2, ap2, tz = m.groups()
        off = 17 if tz.upper() == "PST" else 16
        try:
            dt1 = parse_dt(d1, t1, ap1, cy)
            dt2 = parse_dt(d1, t2, ap2, cy)
            if dt2 < dt1:
                dt2 += timedelta(days=1)
            j1, j2 = dt1 + timedelta(hours=off), dt2 + timedelta(hours=off)
            return f"【日本時間: {j1.strftime('%m/%d %H:%M')} ~ {j2.strftime('%m/%d %H:%M')} JST】（元: {m.group(0)}）"
        except Exception:
            return m.group(0)

    text = re.sub(rf"(?<!元:\s)({d_pat})\s*{t_pat}\s*{dash}\s*{t_pat}\s*{tz_pat}", rep_one, text, flags=re.IGNORECASE)

    def rep_single(m):
        d1, t1, ap1, tz = m.groups()
        off = 17 if tz.upper() == "PST" else 16
        try:
            j1 = parse_dt(d1, t1, ap1, cy) + timedelta(hours=off)
            return f"【日本時間: {j1.strftime('%m/%d %H:%M')} JST】（元: {m.group(0)}）"
        except Exception:
            return m.group(0)

    text = re.sub(rf"(?<!元:\s)({d_pat})\s*{t_pat}\s*{tz_pat}", rep_single, text, flags=re.IGNORECASE)
    return text

def translate_to_ja(text):
    converted = convert_pst_to_jst(text)
    holders = {}
    def hide(m):
        k = f"JSTBLK{len(holders)}END"
        holders[k] = m.group(0)
        return k

    t_text = re.sub(r"【日本時間:.*?（元:.*?）", hide, converted)[:1200]
    time.sleep(2)
    res = None
    try:
        res = GoogleTranslator(source="auto", target="ja").translate(t_text)
    except Exception:
        pass

    if not res:
        try:
            chunks = [t_text[i:i+450] for i in range(0, len(t_text), 450)]
            res = "".join([MyMemoryTranslator(source="en-GB", target="ja-JP").translate(c) or c for c in chunks])
        except Exception:
            res = t_text

    for k, orig in holders.items():
        res = res.replace(k, orig).replace(k.lower(), orig)
    return res

def clean_body(raw_text, title):
    lines = [l.strip() for l in raw_text.splitlines() if l.strip()]
    filtered = []
    skips = ["Global Gaming Services", "Com2uS Platform", "Copyright", "All Right Reserved", "Mobile Ver.", "Notice/Event", "All Games", "List", "Prev", "Next"]
    started = False
    for l in lines:
        if title[:15] in l:
            started = True
        if started:
            if any(w in l for w in skips):
                if l == "List" or "Copyright" in l:
                    break
                continue
            filtered.append(l)
    return "\n".join(filtered) if filtered else "\n".join(lines[:30])

def fetch_notices():
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True, args=["--disable-blink-features=AutomationControlled", "--no-sandbox", "--disable-dev-shm-usage"])
        ctx = browser.new_context(user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36", viewport={"width": 1280, "height": 800}, locale="ja-JP")
        ctx.add_init_script("Object.defineProperty(navigator, 'webdriver', {get: () => undefined})")
        page = ctx.new_page()

        page.goto(TOP_URL, wait_until="domcontentloaded", timeout=60000)
        page.wait_for_timeout(3000)
        page.goto(TARGET_URL, wait_until="domcontentloaded", timeout=60000)
        page.wait_for_timeout(6000)

        lines = [l.strip() for l in page.locator("body").inner_text().splitlines() if l.strip()]
        notices = []
        for i, l in enumerate(lines):
            if any(y in l for y in ["2024-", "2025-", "2026-", "2027-", "2024.", "2025.", "2026.", "2027."]):
                raw_t = lines[i-1] if (len(l) <= 12 and i > 0) else l
                entry = f"{raw_t} ({l})" if (len(l) <= 12 and i > 0) else l
                if entry not in [n["id"] for n in notices] and len(entry) > 8:
                    notices.append({"id": entry, "title": raw_t})

        last_ids = json.load(open(DATA_FILE, "r", encoding="utf-8")) if os.path.exists(DATA_FILE) else []
        new_list = [n for n in notices if n["id"] not in last_ids and is_target_notice(n["title"])]

        details = []
        for item in new_list[:3]:
            try:
                page.get_by_text(item["title"][:25], exact=False).first.click(timeout=10000)
                page.wait_for_timeout(5000)
                details.append({"id": item["id"], "url": page.url, "body": clean_body(page.locator("body").inner_text(), item["title"])})
                page.goto(TARGET_URL, wait_until="domcontentloaded", timeout=60000)
                page.wait_for_timeout(4000)
            except Exception:
                details.append({"id": item["id"], "url": TARGET_URL, "body": ""})

        browser.close()
        return [n["id"] for n in notices], details

def main():
    all_ids, new_items = fetch_notices()
    if not all_ids:
        return
    for item in new_items:
        ja_title = translate_to_ja(item["id"])
        if item["body"]:
            ja_body = translate_to_ja(item["body"])[:1500]
            msg = f"🔔 **The World Of Magic 新着お知らせ**\n**{ja_title}**\n{item['url']}\n━━━━━━━━━━━━━━\n{ja_body}"
        else:
            msg = f"🔔 **The World Of Magic 新着お知らせ**\n**{ja_title}**\n{item['url']}"
        requests.post(WEBHOOK_URL, json={"content": msg})

    with open(DATA_FILE, "w", encoding="utf-8") as f:
        json.dump(all_ids, f, ensure_ascii=False, indent=2)

if __name__ == "__main__":
    main()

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
    lower_title = title.lower()
    return any(kw in lower_title for kw in TARGET_KEYWORDS)

def parse_datetime_with_ampm(date_part, time_part, ampm_part, base_year):
    hour, minute = map(int, time_part.split(":"))
    if ampm_part:
        ap = ampm_part.lower().replace(".", "").strip()
        if ap == "pm" and hour != 12:
            hour += 12
        elif ap == "am" and hour == 12:
            hour = 0

    # "Dec. 2," や "Dec 2" からピリオドとカンマを除去して整形
    date_clean = re.sub(r"[.,]", "", date_part).strip()
    date_clean = re.sub(r"\s+", " ", date_clean)

    if "/" in date_clean:
        parts = date_clean.split("/")
        month = int(parts[0])
        day = int(parts[1])
        year = int(parts[2]) if len(parts) > 2 else base_year
        return datetime(year, month, day, hour, minute)
    else:
        for fmt in ("%b %d %Y", "%B %d %Y"):
            try:
                dt_date = datetime.strptime(f"{date_clean} {base_year}", fmt)
                return dt_date.replace(hour=hour, minute=minute)
            except ValueError:
                continue
    raise ValueError(f"Unsupported date format: {date_part}")

def convert_pst_to_jst(text):
    current_year = datetime.now().year
    # ハイフン(-)、チルダ(~, ～)、エンダッシュ(–)、エムダッシュ(—)、全角ハイフン(－)をすべて許容
    dash_pattern = r"[-~～–—－]"
    date_pattern = r"(?:\d{1,2}/\d{1,2}(?:/\d{2,4})?|[A-Za-z]{3,9}\.?\s+\d{1,2},?)"
    time_pattern = r"(\d{1,2}:\d{2})\s*(am|pm|a\.m\.|p\.m\.)?"
    tz_pattern = r"\(?\s*(PST|PDT)\s*\)?"

    # パターン1: "Dec. 2, 11:30 PM – Dec. 3, 12:30 AM (PST)"（開始・終了の両方に日付あり）
    def replace_two_dates_range(match):
        d1, t1, ap1, d2, t2, ap2, tz = match.groups()
        offset = 17 if tz.upper() == "PST" else 16
        try:
            dt1 = parse_datetime_with_ampm(d1, t1, ap1, current_year)
            dt2 = parse_datetime_with_ampm(d2, t2, ap2, current_year)
            if dt2 < dt1:
                dt2 = dt2.replace(year=dt1.year + 1)
            jst1 = dt1 + timedelta(hours=offset)
            jst2 = dt2 + timedelta(hours=offset)
            return f"【日本時間: {jst1.strftime('%m/%d %H:%M')} ~ {jst2.strftime('%m/%d %H:%M')} JST】（元: {match.group(0)}）"
        except Exception:
            return match.group(0)

    text = re.sub(
        rf"({date_pattern})\s*{time_pattern}\s*{dash_pattern}\s*({date_pattern})\s*{time_pattern}\s*{tz_pattern}",
        replace_two_dates_range,
        text,
        flags=re.IGNORECASE
    )

    # パターン2: "Dec. 2, 11:30 PM – 12:30 AM (PST)"（開始側のみ日付あり）
    def replace_one_date_range(match):
        d1, t1, ap1, t2, ap2, tz = match.groups()
        offset = 17 if tz.upper() == "PST" else 16
        try:
            dt1 = parse_datetime_with_ampm(d1, t1, ap1, current_year)
            dt2 = parse_datetime_with_ampm(d1, t2, ap2, current_year)
            if dt2 < dt1:
                dt2 += timedelta(days=1)
            jst1 = dt1 + timedelta(hours=offset)
            jst2 = dt2 + timedelta(hours=offset)
            return f"【日本時間: {jst1.strftime('%m/%d %H:%M')} ~ {jst2.strftime('%m/%d %H:%M')} JST】（元: {match.group(0)}）"
        except Exception:
            return match.group(0)

    text = re.sub(
        rf"(?<!元:\s)({date_pattern})\s*{time_pattern}\s*{dash_pattern}\s*{time_pattern}\s*{tz_pattern}",
        replace_one_date_range,
        text,
        flags=re.IGNORECASE
    )

    # パターン3: "Dec. 2, 11:30 PM (PST)"（単体日時）
    def replace_single_datetime(match):
        d1, t1, ap1, tz = match.groups()
        offset = 17 if tz.upper() == "PST" else 16
        try:
            dt1 = parse_datetime_with_ampm(d1, t1, ap1, current_year)
            jst1 = dt1 + timedelta(hours=offset)
            return f"【日本時間: {jst1.strftime('%m/%d %H:%M')} JST】（元: {match.group(0)}）"
        except Exception:
            return match.group(0)

    text = re.sub(
        rf"(?<!元:\s)({date_pattern})\s*{time_pattern}\s*{tz_pattern}",
        replace_single_datetime,
        text,
        flags=re.IGNORECASE
    )

    # パターン4: "11:30 PM (PST)" など時刻＋PSTのみの場合
    def replace_time_only(match):
        t1, ap1, tz = match.groups()
        offset = 17 if tz.upper() == "PST" else 16
        try:
            hour, minute = map(int, t1.split(":"))
            if ap1:
                ap = ap1.lower().replace(".", "").strip()
                if ap == "pm" and hour != 12:
                    hour += 12
                elif ap == "am" and hour == 12:
                    hour = 0
            dt = datetime(2000, 1, 1, hour, minute)
            jst_dt = dt + timedelta(hours=offset)
            day_note = "翌日" if jst_dt.day > dt.day else ""
            return f"{day_note}{jst_dt.strftime('%H:%M')} JST（元: {match.group(0)}）"
        except Exception:
            return match.group(0)

    text = re.sub(
        rf"(?<!元:\s)(\b\d{{1,2}}:\d{{2}})\s*(am|pm|a\.m\.|p\.m\.)?\s*{tz_pattern}",
        replace_time_only,
        text,
        flags=re.IGNORECASE
    )
    return text

def translate_to_ja_preserving_jst(text):
    # 1. 先にPST→JST（24時間表記）へ変換
    converted = convert_pst_to_jst(text)

    # 2. 【日本時間: ...】の部分がGoogle翻訳で「午前・午後」に書き換えられないよう一時退避する
    placeholders = {}
    def hide_jst_block(match):
        key = f"JSTBLOCK{len(placeholders)}END"
        placeholders[key] = match.group(0)
        return key

    text_for_trans = re.sub(r"【日本時間:.*?（元:.*?）", hide_jst_block, converted)
    clean_text = text_for_trans[:1200]

    # 3. 日本語へ翻訳
    time.sleep(2)
    translated = None
    try:
        translated = GoogleTranslator(source="auto", target="ja").translate(clean_text)
    except Exception as e:
        print("Google翻訳制限のため予備エンジンへ切替:", e)

    if not translated:
        try:
            chunks = [clean_text[i:i+450] for i in range(0, len(clean_text), 450)]
            translated_chunks = []
            for chunk in chunks:
                time.sleep(1)
                t = MyMemoryTranslator(source="en-GB", target="ja-JP").translate(chunk)
                translated_chunks.append(t if t else chunk)
            translated = "".join(translated_chunks)
        except Exception as e2:
            print("予備翻訳エラー:", e2)
            translated = clean_text

    # 4. 退避していた【日本時間: 12/03 16:30 ~ 12/03 17:30 JST】をそのまま元に戻す
    for key, original_jst in placeholders.items():
        translated = translated.replace(key, original_jst)
        translated = translated.replace(key.lower(), original_jst)

    return translated

def clean_article_body(raw_text, title):
    lines = [line.strip() for line in raw_text.splitlines() if line.strip()]
    filtered = []
    skip_words = [
        "Global Gaming Services", "Com2uS Platform", "Copyright", "All Right Reserved",
        "Mobile Ver.", "Notice/Event", "All Games", "List", "Prev", "Next"
    ]
    started = False
    for line in lines:
        if title[:15] in line:
            started = True
        if started:
            if any(w in line for w in skip_words):
                if "List" == line or "Copyright" in line:
                    break
                continue
            filtered.append(line)
    result = "\n".join(filtered) if filtered else "\n".join(lines[:30])
    return result

def fetch_notices_with_details():
    with sync_playwright() as p:
        browser = p.chromium.launch(
            headless=True,
            args=[
                "--disable-blink-features=AutomationControlled",
                "--no-sandbox",
                "--disable-dev-shm-usage"
            ]
        )
        context = browser.new_context(
            user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
            viewport={"width": 1280, "height": 800},
            locale="ja-JP"
        )
        context.add_init_script("Object.defineProperty(navigator, 'webdriver', {get: () => undefined})")

        page = context.new_page()

        page.goto(TOP_URL, wait_until="domcontentloaded", timeout=60000)
        page.wait_for_timeout(3000)
        page.goto(TARGET_URL, wait_until="domcontentloaded", timeout=60000)
        page.wait_for_timeout(6000)

        body_text = page.locator("body").inner_text()
        lines_all = [line.strip() for line in body_text.splitlines() if line.strip()]
        
        notices = []
        for i, line in enumerate(lines_all):
            if any(y in line for y in ["2024-", "2025-", "2026-", "2027-", "2024.", "2025.", "2026.", "2027."]):
                if len(line) <= 12 and i > 0:
                    raw_title = lines_all[i-1]
                    entry = f"{raw_title} ({line})"
                else:
                    raw_title = line
                    entry = line
                if entry not in [n["id"] for n in notices] and len(entry) > 8:
                    notices.append({"id": entry, "raw_title": raw_title})

        if os.path.exists(DATA_FILE):
            with open(DATA_FILE, "r", encoding="utf-8") as f:
                last_ids = json.load(f)
        else:
            last_ids = []

        new_notices = [
            n for n in notices
            if n["id"] not in last_ids and is_target_notice(n["raw_title"])
        ]
        print(f"新着の対象記事数（Maintenance / Patch Notes）: {len(new_notices)}件")

        detailed_new_items = []
        for item in new_notices[:3]:
            try:
                search_key = item["raw_title"][:25]
                target_elem = page.get_by_text(search_key, exact=False).first
                target_elem.click(timeout=10000)
                page.wait_for_timeout(5000)

                article_url = page.url

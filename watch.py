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

# 通知対象とするタイトルのキーワード（小文字で指定）
TARGET_KEYWORDS = ["maintenance", "patch notes"]

def is_target_notice(title):
    lower_title = title.lower()
    return any(kw in lower_title for kw in TARGET_KEYWORDS)

def convert_pst_to_jst(text):
    # パターン1: "Dec 4, 2026 18:00 - 20:00 PST" や "Dec 4, 2026 18:00 ~ 20:00 PST" の範囲表記
    def replace_range(match):
        date_str = match.group(1)
        year_str = match.group(2)
        start_time = match.group(3)
        end_time = match.group(4)
        tz = match.group(5).upper()
        offset = 17 if tz == "PST" else 16
        try:
            year = int(year_str) if year_str else datetime.now().year
            clean_date = date_str.replace(",", "").strip()
            dt_start = datetime.strptime(f"{clean_date} {year} {start_time}", "%b %d %Y %H:%M")
            dt_end = datetime.strptime(f"{clean_date} {year} {end_time}", "%b %d %Y %H:%M")
            if dt_end < dt_start:
                dt_end += timedelta(days=1)
            jst_start = dt_start + timedelta(hours=offset)
            jst_end = dt_end + timedelta(hours=offset)
            return f"【日本時間: {jst_start.strftime('%m/%d %H:%M')} ～ {jst_end.strftime('%m/%d %H:%M')} JST】（元: {match.group(0)}）"
        except Exception:
            return match.group(0)

    text = re.sub(
        r"([A-Za-z]{3,9}\s+\d{1,2},?)\s*(\d{4})?\s+(\d{1,2}:\d{2})\s*[-~～]\s*(\d{1,2}:\d{2})\s*(PST|PDT)",
        replace_range,
        text,
        flags=re.IGNORECASE
    )

    # パターン2: "Dec 4, 2026 18:00 PST" 単体表記
    def replace_full_date(match):
        date_str = match.group(1)
        year_str = match.group(2)
        time_str = match.group(3)
        tz = match.group(4).upper()
        offset = 17 if tz == "PST" else 16
        try:
            year = int(year_str) if year_str else datetime.now().year
            clean_date = date_str.replace(",", "").strip()
            dt = datetime.strptime(f"{clean_date} {year} {time_str}", "%b %d %Y %H:%M")
            jst_dt = dt + timedelta(hours=offset)
            return f"【日本時間: {jst_dt.strftime('%m/%d %H:%M')} JST】（元: {match.group(0)}）"
        except Exception:
            return match.group(0)

    text = re.sub(
        r"(?<!元:\s)([A-Za-z]{3,9}\s+\d{1,2},?)\s*(\d{4})?\s+(\d{1,2}:\d{2})\s*(PST|PDT)",
        replace_full_date,
        text,
        flags=re.IGNORECASE
    )

    # パターン3: "18:00 - 20:00 PST" や "18:00 PST" など時刻のみの場合
    def replace_time_only(match):
        time_str = match.group(1)
        tz = match.group(2).upper()
        offset = 17 if tz == "PST" else 16
        try:
            dt = datetime.strptime(time_str, "%H:%M")
            jst_dt = dt + timedelta(hours=offset)
            day_note = "翌日" if jst_dt.day > dt.day else ""
            return f"{day_note}{jst_dt.strftime('%H:%M')} JST（元: {match.group(0)}）"
        except Exception:
            return match.group(0)

    text = re.sub(
        r"(?<!元:\s)(?<!\d{2}:\d{2}\s[-~～]\s)(\b\d{1,2}:\d{2})\s*(PST|PDT)\b",
        replace_time_only,
        text,
        flags=re.IGNORECASE
    )
    return text

def translate_to_ja(text):
    clean_text = text[:1200]
    time.sleep(2)
    try:
        res = GoogleTranslator(source="auto", target="ja").translate(clean_text)
        if res:
            return res
    except Exception as e:
        print("Google翻訳制限のため予備エンジンへ切替:", e)

    try:
        chunks = [clean_text[i:i+450] for i in range(0, len(clean_text), 450)]
        translated_chunks = []
        for chunk in chunks:
            time.sleep(1)
            t = MyMemoryTranslator(source="en-GB", target="ja-JP").translate(chunk)
            translated_chunks.append(t if t else chunk)
        return "".join(translated_chunks)
    except Exception as e2:
        print("予備翻訳エラー:", e2)
        return clean_text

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

        # 新着のうち、Maintenance または Patch Notes に該当する記事のみ抽出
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
                article_raw = page.locator("body").inner_text()
                article_body = clean_article_body(article_raw, item["raw_title"])

                detailed_new_items.append({
                    "id": item["id"],
                    "title": item["raw_title"],
                    "url": article_url,
                    "body": article_body
                })

                page.goto(TARGET_URL, wait_until="domcontentloaded", timeout=60000)
                page.wait_for_timeout(4000)
            except Exception as e:
                print(f"記事詳細の取得をスキップ ({item['id']}):", e)
                detailed_new_items.append({
                    "id": item["id"],
                    "title": item["raw_title"],
                    "url": TARGET_URL,
                    "body": ""
                })

        browser.close()
        return [n["id"] for n in notices], detailed_new_items

def main():
    all_ids, new_items = fetch_notices_with_details()
    if not all_ids:
        print("お知らせが取得できませんでした。")
        return

    if new_items:
        for item in new_items:
            jst_title = convert_pst_to_jst(item["id"])
            ja_title = translate_to_ja(jst_title)

            if item["body"]:
                jst_body = convert_pst_to_jst(item["body"])
                ja_body = translate_to_ja(jst_body)
                ja_body = ja_body[:1400]
                message = (
                    f"🔔 **The World Of Magic 新着お知らせ**\n"
                    f"**{ja_title}**\n"
                    f"{item['url']}\n"
                    f"━━━━━━━━━━━━━━\n"
                    f"{ja_body}"
                )
            else:
                message = (
                    f"🔔 **The World Of Magic 新着お知らせ**\n"
                    f"**{ja_title}**\n"
                    f"{item['url']}"
                )

            payload = {"content": message}
            res = requests.post(WEBHOOK_URL, json=payload)
            print(f"Discord送信結果: {res.status_code}")

    # 対象外の記事も含めて既読リストを最新化しておく
    with open(DATA_FILE, "w", encoding="utf-8") as f:
        json.dump(all_ids, f, ensure_ascii=False, indent=2)

if __name__ == "__main__":
    main()

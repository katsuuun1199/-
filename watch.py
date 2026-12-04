import os
import json
import requests
from playwright.sync_api import sync_playwright

TARGET_URL = "https://withhive.com"
WEBHOOK_URL = os.environ["WEBHOOK_URL"]
DATA_FILE = "last_notices.json"

def fetch_notices():
    with sync_playwright() as p:
        # Bot判定を回避するための起動オプションを追加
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
        # 自動操作フラグ(webdriver)を隠す
        context.add_init_script("Object.defineProperty(navigator, 'webdriver', {get: () => undefined})")

        page = context.new_page()
        page.goto(TARGET_URL, wait_until="domcontentloaded", timeout=60000)
        page.wait_for_timeout(7000)

        # 画面にどんな文字が表示されているか確認用に出力
        body_text = page.locator("body").inner_text()
        lines_all = [line.strip() for line in body_text.splitlines() if line.strip()]
        
        notices = []
        # お知らせの行・タイトルを幅広く抽出
        for line in lines_all:
            # 日付（2026- や 2025- など）を含む行や、長めのお知らせタイトルを抽出
            if any(y in line for y in ["2024-", "2025-", "2026-", "2027-"]) and len(line) > 10:
                if line not in notices:
                    notices.append(line)

        print(f"取得できたお知らせ件数: {len(notices)}件")
        if not notices:
            print("--- 画面に表示されている文字（先頭15行） ---")
            for sample in lines_all[:15]:
                print(sample)

        browser.close()
        return notices

def main():
    current_notices = fetch_notices()
    if not current_notices:
        print("お知らせが取得できませんでした。")
        return

    if os.path.exists(DATA_FILE):
        with open(DATA_FILE, "r", encoding="utf-8") as f:
            last_notices = json.load(f)
    else:
        last_notices = []

    new_items = [item for item in current_notices if item not in last_notices]

    if new_items:
        lines = [f"🔔 **The World Of Magic 新着お知らせ**\n{TARGET_URL}"]
        for item in new_items[:5]:
            lines.append(f"・{item}")
        
        payload = {"content": "\n".join(lines)}
        res = requests.post(WEBHOOK_URL, json=payload)
        print(f"Discord送信結果: {res.status_code}")

        with open(DATA_FILE, "w", encoding="utf-8") as f:
            json.dump(current_notices, f, ensure_ascii=False, indent=2)

if __name__ == "__main__":
    main()

import os
import json
import requests
from playwright.sync_api import sync_playwright

TOP_URL = "https://withhive.com"
TARGET_URL = "https://withhive.com/notice/game/32"
WEBHOOK_URL = os.environ["WEBHOOK_URL"]
DATA_FILE = "last_notices.json"

def fetch_notices():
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

        # ① まずトップページを開いて正規の訪問履歴（Cookie）を作る
        page.goto(TOP_URL, wait_until="domcontentloaded", timeout=60000)
        page.wait_for_timeout(3000)

        # ② その後、お知らせページへ移動する
        page.goto(TARGET_URL, wait_until="domcontentloaded", timeout=60000)
        page.wait_for_timeout(6000)

        print("現在のURL:", page.url)

        body_text = page.locator("body").inner_text()
        lines_all = [line.strip() for line in body_text.splitlines() if line.strip()]
        
        notices = []
        # お知らせの行（日付を含む行、またはお知らせリスト内の項目）を抽出
        for i, line in enumerate(lines_all):
            if any(y in line for y in ["2024-", "2025-", "2026-", "2027-", "2024.", "2025.", "2026.", "2027."]):
                # 日付だけの行だった場合、直前の行（タイトル）と結合する
                if len(line) <= 12 and i > 0:
                    entry = f"{lines_all[i-1]} ({line})"
                else:
                    entry = line
                if entry not in notices and len(entry) > 8:
                    notices.append(entry)

        print(f"取得できたお知らせ件数: {len(notices)}件")
        if not notices:
            print("--- 画面に表示されている文字（先頭20行） ---")
            for sample in lines_all[:20]:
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

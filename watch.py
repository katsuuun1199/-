import os
import json
import requests
from playwright.sync_api import sync_playwright

TARGET_URL = "https://withhive.com"
WEBHOOK_URL = os.environ["WEBHOOK_URL"]
DATA_FILE = "last_notices.json"

def fetch_notices():
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(
            user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
        )
        page = context.new_page()
        page.goto(TARGET_URL, wait_until="domcontentloaded", timeout=60000)
        # JavaScriptでお知らせ一覧が描画されるまでしっかり待機
        page.wait_for_timeout(6000)

        notices = []
        # お知らせ詳細へのリンク（/notice/32/数字 など）を幅広く取得
        links = page.locator("a[href*='/notice/']").all()
        for link in links:
            href = link.get_attribute("href") or ""
            text = " ".join(link.inner_text().split())
            # ゲーム一覧の切り替えリンク(/notice/game/)を除外し、記事詳細のみ抽出
            if "/notice/game/" not in href and any(c.isdigit() for c in href) and len(text) > 3:
                full_url = f"https://withhive.com{href}" if href.startswith("/") else href
                if not any(n["url"] == full_url for n in notices):
                    notices.append({"title": text, "url": full_url})

        print(f"取得できたお知らせ件数: {len(notices)}件")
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

    last_urls = {item["url"] for item in last_notices}
    new_items = [item for item in current_notices if item["url"] not in last_urls]

    if new_items:
        # 一度に大量通知されるのを防ぐため最新5件までに制限
        lines = ["🔔 **The World Of Magic 新着お知らせ**"]
        for item in new_items[:5]:
            lines.append(f"・[{item['title']}]({item['url']})")
        
        payload = {"content": "\n".join(lines)}
        requests.post(WEBHOOK_URL, json=payload)

        with open(DATA_FILE, "w", encoding="utf-8") as f:
            json.dump(current_notices, f, ensure_ascii=False, indent=2)

if __name__ == "__main__":
    main()

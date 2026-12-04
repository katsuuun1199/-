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
        page.goto(TARGET_URL, wait_until="networkidle", timeout=60000)
        page.wait_for_timeout(5000)

        notices = []
        # お知らせ一覧の行（テーブルの行やリスト項目）からタイトルを取得
        rows = page.locator("table tbody tr, .board_list li, .notice_list li, [class*='list'] tr").all()
        for row in rows:
            text = " ".join(row.inner_text().split())
            # 「一致する記事がありません」等のメッセージや短すぎる行を除外
            if len(text) > 8 and "No search results" not in text and "일치하는 게시물이 없습니다" not in text:
                if text not in notices:
                    notices.append(text)

        # 上記で見つからない場合、リンク要素すべてをバックアップとして確認
        if not notices:
            for link in page.locator("a").all():
                href = link.get_attribute("href") or ""
                text = " ".join(link.inner_text().split())
                if "/notice/" in href and "/game/" not in href and len(text) > 5:
                    if text not in notices:
                        notices.append(text)

        print(f"取得できたお知らせ件数: {len(notices)}件")
        for n in notices[:3]:
            print("サンプル:", n)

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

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
        page = browser.new_page()
        page.goto(TARGET_URL, wait_until="networkidle", timeout=60000)
        page.wait_for_timeout(3000)

        notices = []
        links = page.locator("a[href*='/notice/']").all()
        for link in links:
            href = link.get_attribute("href")
            text = " ".join(link.inner_text().split())
            if href and any(char.isdigit() for char in href.split("/")[-1]) and len(text) > 5:
                full_url = f"https://withhive.com{href}" if href.startswith("/") else href
                if not any(n["url"] == full_url for n in notices):
                    notices.append({"title": text, "url": full_url})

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
        lines = ["🔔 **The World Of Magic 新着お知らせ**"]
        for item in new_items:
            lines.append(f"・[{item['title']}]({item['url']})")
        
        payload = {"content": "\n".join(lines)}
        requests.post(WEBHOOK_URL, json=payload)

        with open(DATA_FILE, "w", encoding="utf-8") as f:
            json.dump(current_notices, f, ensure_ascii=False, indent=2)

if __name__ == "__main__":
    main()

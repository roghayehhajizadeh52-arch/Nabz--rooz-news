
import os
import json
import re
import urllib.request
import xml.etree.ElementTree as ET
from html.parser import HTMLParser

BOT_TOKEN = os.environ["BOT_TOKEN"]
GEMINI_API_KEY = os.environ["GEMINI_API_KEY"]
CHANNEL = "@Nabzerooznews"

MODEL = "gemini-3.8-flash"

FEEDS = {
    "ایسنا": "https://www.isna.ir/rss",
    "ایرنا": "https://www.irna.ir/rss",
    "دیجیاتو": "https://digiato.com/feed/"
}

STATE_FILE = "seen.json"


class TextExtractor(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts = []
        self.skip = 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style", "nav", "footer", "header", "svg"):
            self.skip += 1

    def handle_endtag(self, tag):
        if tag in ("script", "style", "nav", "footer", "header", "svg"):
            self.skip = max(0, self.skip - 1)

    def handle_data(self, data):
        if not self.skip:
            value = data.strip()
            if value:
                self.parts.append(value)


def get_page_text(url):
    req = urllib.request.Request(
        url, headers={"User-Agent": "Mozilla/5.0"}
    )
    with urllib.request.urlopen(req, timeout=25) as response:
        html = response.read().decode("utf-8", errors="ignore")

    parser = TextExtractor()
    parser.feed(html)
    return " ".join(parser.parts)[:10000]


def summarize(text):
    prompt = (
        "شما دبیر سرویس خبری فارسی هستید. "
        "متن زیر را در ۲ تا ۳ جمله فارسی روان، دقیق و بی‌طرفانه خلاصه کن. "
        "فقط اطلاعات موجود در متن را بیان کن. "
        "نظر شخصی، تیتر تبلیغاتی یا اطلاعات ساختگی اضافه نکن. "
        "فقط متن خلاصه را برگردان.\n\n"
        + text[:10000]
    )

    data = json.dumps({
        "contents": [{
            "parts": [{"text": prompt}]
        }]
    }).encode("utf-8")

    req = urllib.request.Request(
        f"https://generativelanguage.googleapis.com/v1beta/models/{MODEL}:generateContent",
        data=data,
        headers={
            "Content-Type": "application/json",
            "x-goog-api-key": GEMINI_API_KEY
        }
    )

    with urllib.request.urlopen(req, timeout=60) as response:
        result = json.loads(response.read())

    return result["candidates"][0]["content"]["parts"][0]["text"].strip()


def load_seen():
    try:
        with open(STATE_FILE, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def get_news(url):
    req = urllib.request.Request(
        url, headers={"User-Agent": "Mozilla/5.0"}
    )
    with urllib.request.urlopen(req, timeout=30) as response:
        root = ET.fromstring(response.read())

    items = root.findall(".//item")
    if not items:
        items = root.findall(".//{*}entry")

    results = []

    for item in items[:15]:
        title = item.findtext("title") or ""
        link = item.findtext("link") or ""

        if not link:
            element = item.find("link")
            if element is not None:
                link = element.attrib.get("href", "")

        description = (
            item.findtext("description")
            or item.findtext("{*}summary")
            or ""
        )

        guid = item.findtext("guid") or item.findtext("id") or link

        if title and link:
            results.append({
                "id": guid or link,
                "title": title.strip(),
                "link": link.strip(),
                "description": re.sub(r"<[^>]+>", " ", description)
            })

    return results


def send_news(item, source, summary):
    message = (
        f"{item['title']}\n\n"
        f"{summary}\n\n"
        f"منبع: {source}\n"
        f"مشاهده متن کامل خبر:\n{item['link']}"
    )

    data = json.dumps({
        "chat_id": CHANNEL,
        "text": message
    }).encode("utf-8")

    req = urllib.request.Request(
        f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage",
        data=data,
        headers={"Content-Type": "application/json"}
    )

    with urllib.request.urlopen(req, timeout=30) as response:
        result = json.loads(response.read())

    if not result.get("ok"):
        raise Exception(str(result))


def main():
    seen = load_seen()

    for source, feed in FEEDS.items():
        try:
            articles = get_news(feed)
            old_ids = seen.get(feed, [])

            if not old_ids:
                selected = articles[:1]
            else:
                selected = [
                    a for a in reversed(articles)
                    if a["id"] not in old_ids
                ]

            for article in selected:
                try:
                    article_text = get_page_text(article["link"])

                    if len(article_text) < 300:
                        article_text = article["description"]

                    if len(article_text) < 100:
                        print("Insufficient article text:", article["link"])
                        continue

                    summary = summarize(article_text)
                    send_news(article, source, summary)

                    old_ids.append(article["id"])
                    print("Published:", article["title"])

                except Exception as error:
                    print("Article error:", article["link"], error)

            seen[feed] = list(dict.fromkeys(old_ids))[-100:]

        except Exception as error:
            print("Feed error:", feed, error)

    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(seen, f, ensure_ascii=False, indent=2)


if __name__ == "__main__":
    main()


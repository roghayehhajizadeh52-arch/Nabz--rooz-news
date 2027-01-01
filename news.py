
import os
import json
import re
import time
import html
import urllib.request
import urllib.parse
import xml.etree.ElementTree as ET
from html.parser import HTMLParser

BOT_TOKEN = os.environ["BOT_TOKEN"]
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "")
CHANNEL = "@Nabzerooznews"
MODEL = "gemini-3.8-flash"

FEEDS = {
    "ایسنا": "https://www.isna.ir/rss",
    "ایرنا": "https://www.irna.ir/rss",
    "دیجیاتو": "https://digiato.com/feed/"
}

SEEN_FILE = "seen.json"


class ArticleParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts = []
        self.in_paragraph = False
        self.skip = 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style", "nav", "footer", "header"):
            self.skip += 1
        if tag == "p" and self.skip == 0:
            self.in_paragraph = True

    def handle_endtag(self, tag):
        if tag in ("script", "style", "nav", "footer", "header"):
            self.skip = max(0, self.skip - 1)
        if tag == "p":
            self.in_paragraph = False

    def handle_data(self, data):
        text = data.strip()
        if text and self.in_paragraph and self.skip == 0:
            self.parts.append(text)


def get_page_text(url):
    try:
        req = urllib.request.Request(
            url,
            headers={"User-Agent": "Mozilla/5.0"}
        )
        with urllib.request.urlopen(req, timeout=15) as response:
            page = response.read().decode("utf-8", errors="ignore")

        parser = ArticleParser()
        parser.feed(page)
        return " ".join(parser.parts)[:10000]
    except Exception as e:
        print("Article fetch error:", e)
        return ""


def get_summary(title, description, link):
    if not GEMINI_API_KEY:
        return description[:700] or "خلاصه خبر در دسترس نیست."

    article = get_page_text(link)
    source_text = article if len(article) > 300 else description

    if not source_text:
        source_text = title

    prompt = f"""
تو دبیر تحریریه یک رسانه خبری فارسی هستی.
خبر زیر را دقیق، بی‌طرفانه و بدون افزودن اطلاعات تازه
در ۲ تا ۳ جمله خلاصه کن.
از اغراق و قضاوت شخصی خودداری کن.
فقط متن خلاصه را بنویس.

عنوان:
{title}

متن خبر:
{source_text[:9000]}
"""

    url = (
        "https://generativelanguage.googleapis.com/v1beta/models/"
        + MODEL + ":generateContent"
    )

    payload = {
        "contents": [{
            "parts": [{"text": prompt}]
        }],
        "generationConfig": {
            "temperature": 0.2,
            "maxOutputTokens": 250
        }
    }

    request = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "x-goog-api-key": GEMINI_API_KEY
        },
        method="POST"
    )

    try:
        with urllib.request.urlopen(request, timeout=45) as response:
            result = json.loads(response.read().decode("utf-8"))

        return result["candidates"][0]["content"]["parts"][0]["text"].strip()

    except Exception as e:
        print("Gemini error:", e)
        return description[:700] or "خلاصه خبر در دسترس نیست."


def send_telegram(title, summary, source, link):
    message = (
        f"📰 <b>{html.escape(title)}</b>\n\n"
        f"{html.escape(summary)}\n\n"
        f"📌 منبع: {html.escape(source)}\n"
        f"🔗 <a href=\"{html.escape(link, quote=True)}\">مشاهده خبر</a>\n\n"
        f"<b>نبض روز</b>"
    )

    url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage"

    payload = {
        "chat_id": CHANNEL,
        "text": message,
        "parse_mode": "HTML",
        "disable_web_page_preview": True
    }

    request = urllib.request.Request(
        url,
        data=urllib.parse.urlencode(payload).encode("utf-8"),
        method="POST"
    )

    with urllib.request.urlopen(request, timeout=30) as response:
        result = json.loads(response.read().decode("utf-8"))

    if not result.get("ok"):
        raise Exception(result)

    return True


def clean_text(value):
    value = re.sub(r"<[^>]+>", " ", value or "")
    value = html.unescape(value)
    return re.sub(r"\s+", " ", value).strip()


def read_feed(url):
    request = urllib.request.Request(
        url,
        headers={"User-Agent": "Mozilla/5.0"}
    )

    with urllib.request.urlopen(request, timeout=25) as response:
        data = response.read()

    root = ET.fromstring(data)
    items = []

    for item in root.iter():
        if item.tag.split("}")[-1] not in ("item", "entry"):
            continue

        values = {}

        for child in item:
            key = child.tag.split("}")[-1]
            if key == "link" and child.attrib.get("href"):
                values[key] = child.attrib["href"]
            elif child.text:
                values[key] = child.text

        title = clean_text(values.get("title", ""))
        link = values.get("link", "").strip()
        description = clean_text(
            values.get("description")
            or values.get("summary")
            or values.get("content")
            or ""
        )

        uid = (
            values.get("guid")
            or values.get("id")
            or link
        )

        if title and link:
            items.append({
                "id": uid,
                "title": title,
                "link": link,
                "description": description
            })

    return items


def main():
    try:
        with open(SEEN_FILE, "r", encoding="utf-8") as file:
            seen = set(json.load(file))
    except Exception:
        seen = set()

    new_seen = set(seen)

    for source, feed_url in FEEDS.items():
        print("Checking:", source)

        try:
            articles = read_feed(feed_url)
            articles = list(reversed(articles))

            for article in articles:
                uid = source + ":" + article["id"]

                if uid in seen:
                    continue

                summary = get_summary(
                    article["title"],
                    article["description"],
                    article["link"]
                )

                send_telegram(
                    article["title"],
                    summary,
                    source,
                    article["link"]
                )

                new_seen.add(uid)
                print("Published:", article["title"])
                time.sleep(2)

        except Exception as e:
            print("Feed error:", source, e)

    with open(SEEN_FILE, "w", encoding="utf-8") as file:
        json.dump(list(new_seen), file, ensure_ascii=False, indent=2)


if __name__ == "__main__":
    main()

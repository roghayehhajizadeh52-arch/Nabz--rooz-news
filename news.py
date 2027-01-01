
import os
import json
import re
import time
import html
import urllib.request
import urllib.parse
import xml.etree.ElementTree as ET
from html.parser import HTMLParser
from urllib.parse import urljoin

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


class PageParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.paragraphs = []
        self.images = []
        self.in_paragraph = False
        self.skip = 0

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)

        if tag in ("script", "style", "nav", "footer", "header"):
            self.skip += 1

        if tag == "p" and self.skip == 0:
            self.in_paragraph = True

        if tag == "img":
            src = attrs.get("src") or attrs.get("data-src")
            if src:
                self.images.append(src)

        if tag == "meta":
            prop = attrs.get("property", "")
            name = attrs.get("name", "")
            if prop == "og:image" or name == "twitter:image":
                content = attrs.get("content")
                if content:
                    self.images.insert(0, content)

    def handle_endtag(self, tag):
        if tag in ("script", "style", "nav", "footer", "header"):
            self.skip = max(0, self.skip - 1)

        if tag == "p":
            self.in_paragraph = False

    def handle_data(self, data):
        value = data.strip()
        if value and self.in_paragraph and self.skip == 0:
            self.paragraphs.append(value)


def fetch_page(url):
    try:
        request = urllib.request.Request(
            url,
            headers={"User-Agent": "Mozilla/5.0"}
        )

        with urllib.request.urlopen(request, timeout=20) as response:
            page = response.read().decode("utf-8", errors="ignore")

        parser = PageParser()
        parser.feed(page)

        text = " ".join(parser.paragraphs)[:10000]

        image_url = None
        for candidate in parser.images:
            candidate = urljoin(url, candidate)
            if candidate.startswith(("http://", "https://")):
                image_url = candidate
                break

        return text, image_url

    except Exception as error:
        print("Page fetch error:", error)
        return "", None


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
    articles = []

    for item in root.iter():
        if item.tag.split("}")[-1] not in ("item", "entry"):
            continue

        values = {}
        image_url = None

        for child in item:
            key = child.tag.split("}")[-1]

            if key == "link":
                href = child.attrib.get("href")
                if href:
                    values["link"] = href
                elif child.text:
                    values["link"] = child.text

            elif key in ("enclosure", "content", "thumbnail"):
                candidate = (
                    child.attrib.get("url")
                    or child.attrib.get("href")
                )
                if candidate and candidate.startswith(("http://", "https://")):
                    image_url = candidate

            elif child.text:
                values[key] = child.text

        title = clean_text(values.get("title", ""))
        link = values.get("link", "").strip()

        description = clean_text(
            values.get("description")
            or values.get("summary")
            or values.get("encoded")
            or ""
        )

        # جست‌وجوی عکس در تگ‌های تصویری RSS
        if not image_url:
            for child in item.iter():
                if child.tag.split("}")[-1] in ("content", "thumbnail"):
                    candidate = child.attrib.get("url")
                    if candidate and candidate.startswith(("http://", "https://")):
                        image_url = candidate
                        break

        # جست‌وجوی عکس در متن HTML خبر
        if not image_url:
            match = re.search(
                r'<img[^>]+src=["\']([^"\']+)["\']',
                values.get("description", ""),
                re.IGNORECASE
            )
            if match:
                image_url = urljoin(link, match.group(1))

        uid = values.get("guid") or values.get("id") or link

        if title and link:
            articles.append({
                "id": uid,
                "title": title,
                "link": link,
                "description": description,
                "image": image_url
            })

    return articles


def get_summary(title, description, link, article_text):
    if not GEMINI_API_KEY:
        return description[:700] or "خلاصه خبر در دسترس نیست."

    source_text = article_text if len(article_text) > 300 else description

    if not source_text:
        source_text = title

    prompt = f"""
تو دبیر تحریریه یک رسانه خبری فارسی هستی.
خبر زیر را در ۲ تا ۳ جمله خلاصه کن.
خلاصه باید دقیق، بی‌طرفانه و بدون افزودن اطلاعات تازه باشد.
فقط متن خلاصه را بنویس.

عنوان:
{title}

متن خبر:
{source_text[:9000]}
"""

    api_url = (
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
        api_url,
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

    except Exception as error:
        print("Gemini error:", error)
        return description[:700] or "خلاصه خبر در دسترس نیست."


def send_message(title, summary, source, link):
    message = (
        f"📰 <b>{html.escape(title)}</b>\n\n"
        f"{html.escape(summary)}\n\n"
        f"📌 منبع: {html.escape(source)}\n"
        f"🔗 <a href=\"{html.escape(link, quote=True)}\">مشاهده خبر</a>\n\n"
        f"<b><a href=\"https://t.me/Nabzerooznews\">نبض روز</a></b>"
    )

    api_url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage"

    payload = {
        "chat_id": CHANNEL,
        "text": message,
        "parse_mode": "HTML",
        "disable_web_page_preview": True
    }

    request = urllib.request.Request(
        api_url,
        data=urllib.parse.urlencode(payload).encode("utf-8"),
        method="POST"
    )

    with urllib.request.urlopen(request, timeout=30) as response:
        result = json.loads(response.read().decode("utf-8"))

    if not result.get("ok"):
        raise Exception(result)

    return True


def send_photo(title, summary, source, link, image_url):
    caption = (
        f"📰 <b>{html.escape(title)}</b>\n\n"
        f"{html.escape(summary)}\n\n"
        f"📌 منبع: {html.escape(source)}\n"
        f"🔗 <a href=\"{html.escape(link, quote=True)}\">مشاهده خبر</a>\n\n"
        f"<b><a href=\"https://t.me/Nabzerooznews\">نبض روز</a></b>"
    )

    # محدودیت کپشن تلگرام
    if len(caption) > 1000:
        caption = caption[:990] + "…"

    api_url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendPhoto"

    payload = {
        "chat_id": CHANNEL,
        "photo": image_url,
        "caption": caption,
        "parse_mode": "HTML"
    }

    request = urllib.request.Request(
        api_url,
        data=urllib.parse.urlencode(payload).encode("utf-8"),
        method="POST"
    )

    with urllib.request.urlopen(request, timeout=45) as response:
        result = json.loads(response.read().decode("utf-8"))

    if not result.get("ok"):
        raise Exception(result)

    return True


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

                print("Processing:", article["title"])

                article_text, page_image = fetch_page(article["link"])

                summary = get_summary(
                    article["title"],
                    article["description"],
                    article["link"],
                    article_text
                )

                image_url = article["image"] or page_image

                try:
                    if image_url:
                        send_photo(
                            article["title"],
                            summary,
                            source,
                            article["link"],
                            image_url
                        )
                        print("Published with image:", article["title"])
                    else:
                        send_message(
                            article["title"],
                            summary,
                            source,
                            article["link"]
                        )
                        print("Published without image:", article["title"])

                except Exception as photo_error:
                    print("Photo failed, trying text:", photo_error)

                    send_message(
                        article["title"],
                        summary,
                        source,
                        article["link"]
                    )

                new_seen.add(uid)
                time.sleep(2)

        except Exception as error:
            print("Feed error:", source, error)

    with open(SEEN_FILE, "w", encoding="utf-8") as file:
        json.dump(
            list(new_seen),
            file,
            ensure_ascii=False,
            indent=2
        )


if __name__ == "__main__":
    main()

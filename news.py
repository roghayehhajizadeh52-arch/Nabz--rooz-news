
import os
import json
import re
import time
import html
import urllib.request
import urllib.parse
import urllib.error
import xml.etree.ElementTree as ET
from html.parser import HTMLParser
from urllib.parse import urljoin

BOT_TOKEN = os.environ["BOT_TOKEN"]
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "")

CHANNEL = "@Nabzerooznews"

BALE_BOT_TOKEN = os.environ.get("BALE_BOT_TOKEN", "")
BALE_CHANNEL = os.environ.get("BALE_CHAT_ID", "@Nabzerooznews")

MODEL = "gemini-3.8-flash"

FEEDS = {
    "ایسنا": "https://www.isna.ir/rss",
    "ایرنا": "https://www.irna.ir/rss",
    "دیجیاتو": "https://digiato.com/feed/"
}

SEEN_FILE = "seen.json"
HISTORY_FILE = "editorial_history.json"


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
                if candidate and candidate.startswith(
                    ("http://", "https://")
                ):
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

        if not image_url:
            for child in item.iter():
                if child.tag.split("}")[-1] in (
                    "content", "thumbnail"
                ):
                    candidate = child.attrib.get("url")
                    if candidate and candidate.startswith(
                        ("http://", "https://")
                    ):
                        image_url = candidate
                        break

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


def load_history():
    try:
        with open(HISTORY_FILE, "r", encoding="utf-8") as file:
            data = json.load(file)
            return data if isinstance(data, list) else []
    except Exception:
        return []


def editorial_review(title, description, source, article_text, history):

    fallback = {
        "publish": True,
        "duplicate": False,
        "summary": description[:700] or "خلاصه خبر در دسترس نیست.",
        "reason": "بررسی هوشمند در دسترس نبود."
    }

    if not GEMINI_API_KEY:
        return fallback

    prompt = f"""
تو دبیر ارشد تحریریه رسانه خبری «نبض روز» هستی.

خبرها باید با معیار اهمیت عمومی انتخاب شوند.

قواعد تصمیم‌گیری:
۱. اخبار مهم ملی، سیاسی، اقتصادی،
اجتماعی، فناوری، سلامت و محیط زیست را حفظ کن.

۲. خبرهای شهرستانی فقط در صورت اهمیت واقعی
و اثرگذاری عمومی منتشر شوند.

۳. نمونه خبرهای محلی مهم:
بحران و حوادث مهم، تصمیمات اثرگذار مدیریتی،
سرمایه‌گذاری، اشتغال، سلامت، آموزش،
زیرساخت و محیط زیست.

۴. خبرهای کم‌اهمیت محلی را رد کن؛
مانند بازدیدهای تشریفاتی، جلسات معمولی،
تقدیرها، افتتاحیه‌های کم‌اهمیت و اطلاعیه‌های روزمره.

۵. خبرهای مهم شهرستانی را صرفاً به دلیل محلی بودن رد نکن.

۶. خبرهای تکراری را تشخیص بده.
اگر موضوع و رویداد اصلی با خبر قبلی یکسان است،
حتی با عنوان یا منبع متفاوت، تکراری محسوب می‌شود.

۷. خبرهای مربوط به یک رویداد را با خبرهای مستقل
اشتباه نگیر. فقط در صورت یکسان بودن رویداد اصلی
آن را تکراری اعلام کن.

۸. اگر خبر مهم و غیرتکراری است،
آن را در ۲ تا ۳ جمله خلاصه کن.

۹. اطلاعاتی که در متن خبر وجود ندارد اضافه نکن.

۱۰. اگر درباره اهمیت یا تکراری بودن خبر مطمئن نیستی،
آن را بدون حذف بی‌دلیل حفظ کن.

سوابق خبرهای منتشرشده:
{json.dumps(history[-100:], ensure_ascii=False)}

منبع خبر: {source}

عنوان:
{title}

توضیحات:
{description}

متن خبر:
{article_text[:6000]}

فقط JSON معتبر برگردان:
{{
  "publish": true,
  "duplicate": false,
  "summary": "خلاصه خبر",
  "reason": "دلیل تصمیم"
}}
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
            "temperature": 0.1,
            "maxOutputTokens": 350,
            "responseMimeType": "application/json"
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

        answer = result["candidates"][0]["content"]["parts"][0]["text"]
        decision = json.loads(answer)

        return {
            "publish": bool(decision.get("publish", True)),
            "duplicate": bool(decision.get("duplicate", False)),
            "summary": decision.get("summary", "") or fallback["summary"],
            "reason": decision.get("reason", "")
        }

    except Exception as error:
        print("Editorial review error:", error)
        return fallback


# ---------------- TELEGRAM ----------------

def send_message(title, summary, source, link):
    message = (
        f"🔴 <b>{html.escape(title)}</b>\n\n"
        f"🟨 {html.escape(summary)}\n\n"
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
        f"🔴 <b>{html.escape(title)}</b>\n\n"
        f"🟨 {html.escape(summary)}\n\n"
        f"📌 منبع: {html.escape(source)}\n"
        f"🔗 <a href=\"{html.escape(link, quote=True)}\">مشاهده خبر</a>\n\n"
        f"<b><a href=\"https://t.me/Nabzerooznews\">نبض روز</a></b>"
    )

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


# ---------------- BALE ----------------

def bale_api(method, payload):
    if not BALE_BOT_TOKEN:
        print("Bale token missing; skipping Bale.")
        return False

    api_url = (
        f"https://tapi.bale.ai/bot{BALE_BOT_TOKEN}/{method}"
    )

    request = urllib.request.Request(
        api_url,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST"
    )

    try:
        with urllib.request.urlopen(request, timeout=45) as response:
            response_text = response.read().decode("utf-8", errors="replace")

        print("Bale API raw response:", response_text)

        result = json.loads(response_text)

        if not result.get("ok"):
            raise Exception(result)

        return True

    except urllib.error.HTTPError as error:
        response_text = error.read().decode("utf-8", errors="replace")
        print("Bale HTTP status:", error.code)
        print("Bale error details:", response_text)
        raise

    except Exception as error:
        print("Bale API error:", str(error))
        raise



def send_bale_message(title, summary, source, link):
    keyboard = {
        "inline_keyboard": [
            [
                {
                    "text": "🔗 مشاهده متن کامل خبر",
                    "url": link
                }
            ],
            [
                {
                    "text": "📢 عضویت در کانال نبض روز",
                    "url": "https://ble.ir/Nabzerooznews"
                }
            ]
        ]
    }

    message = (
        f"🔴 {title}\n\n"
        f"🟨 {summary}\n\n"
        f"📌 منبع: {source}"
    )

    return bale_api("sendMessage", {
        "chat_id": BALE_CHANNEL,
        "text": message,
        "reply_markup": json.dumps(keyboard, ensure_ascii=False)
    })


def send_bale_photo(title, summary, source, link, image_url):
    keyboard = {
        "inline_keyboard": [
            [
                {
                    "text": "🔗 مشاهده متن کامل خبر",
                    "url": link
                }
            ],
            [
                {
                    "text": "📢 عضویت در کانال نبض روز",
                    "url": "https://ble.ir/Nabzerooznews"
                }
            ]
        ]
    }

    caption = (
        f"🔴 {title}\n\n"
        f"🟨 {summary}\n\n"
        f"📌 منبع: {source}"
    )

    return bale_api("sendPhoto", {
        "chat_id": BALE_CHANNEL,
        "photo": image_url,
        "caption": caption,
        "reply_markup": json.dumps(keyboard, ensure_ascii=False)
    })


def save_json(path, data):
    with open(path, "w", encoding="utf-8") as file:
        json.dump(
            data,
            file,
            ensure_ascii=False,
            indent=2
        )


def main():
    try:
        with open(SEEN_FILE, "r", encoding="utf-8") as file:
            seen = set(json.load(file))
    except Exception:
        seen = set()

    history = load_history()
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

                print("Reviewing:", article["title"])

                article_text, page_image = fetch_page(article["link"])

                decision = editorial_review(
                    article["title"],
                    article["description"],
                    source,
                    article_text,
                    history
                )

                if decision["duplicate"]:
                    print("Skipped duplicate:", article["title"])
                    new_seen.add(uid)
                    continue

                if not decision["publish"]:
                    print(
                        "Skipped low importance:",
                        article["title"],
                        decision.get("reason", "")
                    )
                    new_seen.add(uid)
                    continue

                summary = decision["summary"]
                image_url = article["image"] or page_image

                # ارسال به تلگرام
                try:
                    if image_url:
                        try:
                            send_photo(
                                article["title"],
                                summary,
                                source,
                                article["link"],
                                image_url
                            )
                            print("Telegram photo published:", article["title"])

                        except Exception as photo_error:
                            print("Telegram photo failed:", photo_error)
                            send_message(
                                article["title"],
                                summary,
                                source,
                                article["link"]
                            )
                            print("Telegram text published:", article["title"])

                    else:
                        send_message(
                            article["title"],
                            summary,
                            source,
                            article["link"]
                        )
                        print("Telegram text published:", article["title"])

                except Exception as telegram_error:
                    print("Telegram publish error:", telegram_error)
                    continue

                # ارسال مستقل به بله
                try:
                    if BALE_BOT_TOKEN:
                        if image_url:
                            try:
                                send_bale_photo(
                                    article["title"],
                                    summary,
                                    source,
                                    article["link"],
                                    image_url
                                )
                                print("Bale photo published:", article["title"])

                            except Exception as bale_photo_error:
                                print("Bale photo failed:", bale_photo_error)
                                send_bale_message(
                                    article["title"],
                                    summary,
                                    source,
                                    article["link"]
                                )
                                print("Bale text published:", article["title"])

                        else:
                            send_bale_message(
                                article["title"],
                                summary,
                                source,
                                article["link"]
                            )
                            print("Bale text published:", article["title"])

                    else:
                        print("Bale token not configured.")

                except Exception as bale_error:
                    print("Bale publish error:", bale_error)

                new_seen.add(uid)

                history.append({
                    "title": article["title"],
                    "summary": summary,
                    "source": source
                })

                history = history[-100:]

                time.sleep(2)

        except Exception as error:
            print("Feed error:", source, error)

    save_json(SEEN_FILE, list(new_seen))
    save_json(HISTORY_FILE, history)

    print("News engine finished.")


if __name__ == "__main__":
    main()
        

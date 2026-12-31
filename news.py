import os
import json
import urllib.request
import xml.etree.ElementTree as ET

BOT_TOKEN = os.environ["BOT_TOKEN"]
CHANNEL = "@Nabzerooznews"

FEEDS = [
    "https://www.isna.ir/rss",
    "https://www.irna.ir/rss",
    "https://digiato.com/feed/",
]

STATE_FILE = "seen.json"


def read_state():
    try:
        with open(STATE_FILE, "r", encoding="utf-8") as f:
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

    news = []
    for item in items[:10]:
        title = item.findtext("title") or ""
        link = item.findtext("link") or ""

        if not link:
            link_element = item.find("link")
            if link_element is not None:
                link = link_element.attrib.get("href", "")

        guid = item.findtext("guid") or item.findtext("id") or link

        if title and link:
            news.append({
                "id": guid or link,
                "title": title.strip(),
                "link": link.strip()
            })

    return news


def send_news(title, link):
    message = f"{title}\n{link}"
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
        raise Exception("Telegram send failed")


def main():
    seen = read_state()

    for feed in FEEDS:
        try:
            news = get_news(feed)
            if not news:
                continue

            old_ids = seen.get(feed, [])

            if not old_ids:
                selected = news[:1]
            else:
                selected = [
                    item for item in reversed(news)
                    if item["id"] not in old_ids
                ]

            for item in selected:
                send_news(item["title"], item["link"])
                old_ids.append(item["id"])

            seen[feed] = list(dict.fromkeys(old_ids))[-100:]

        except Exception as error:
            print(f"Feed error: {feed} - {error}")

    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(seen, f, ensure_ascii=False, indent=2)


if __name__ == "__main__":
    main()

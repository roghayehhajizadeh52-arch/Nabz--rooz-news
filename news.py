import os
import json
import urllib.request
import xml.etree.ElementTree as ET

TOKEN = os.environ["BOT_TOKEN"]
CHANNEL = "@Nabzerooznews"

FEEDS = [
    "https://www.isna.ir/rss",
    "https://www.irna.ir/rss",
    "https://digiato.com/feed/"
]

STATE_FILE = "seen.json"


def load_seen():
    try:
        with open(STATE_FILE, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def get_news(url):
    request = urllib.request.Request(
        url, headers={"User-Agent": "Mozilla/5.0"}
    )
    with urllib.request.urlopen(request, timeout=30) as response:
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

        if title and link:
            results.append({
                "id": item.findtext("guid") or item.findtext("id") or link,
                "title": title.strip(),
                "link": link.strip()
            })

    return results


def send_news(item):
    message = item["title"] + "\n" + item["link"]

    data = json.dumps({
        "chat_id": CHANNEL,
        "text": message
    }).encode("utf-8")

    request = urllib.request.Request(
        f"https://api.telegram.org/bot{TOKEN}/sendMessage",
        data=data,
        headers={"Content-Type": "application/json"}
    )

    with urllib.request.urlopen(request, timeout=30) as response:
        result = json.loads(response.read())

    if not result.get("ok"):
        raise Exception(str(result))


def main():
    seen = load_seen()

    for feed in FEEDS:
        try:
            articles = get_news(feed)
            old = seen.get(feed, [])

            if not old:
                new_articles = articles[:1]
            else:
                new_articles = [
                    a for a in reversed(articles)
                    if a["id"] not in old
                ]

            for article in new_articles:
                send_news(article)
                old.append(article["id"])

            seen[feed] = list(dict.fromkeys(old))[-100:]

        except Exception as error:
            print("Feed error:", feed, error)

    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(seen, f, ensure_ascii=False, indent=2)


if __name__ == "__main__":
    main()

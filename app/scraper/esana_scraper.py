import requests
from datetime import datetime
from textblob import TextBlob

ESANA_API = "https://esana-api.vercel.app/EsanaV3"

def compute_word_count(text: str) -> int:
    return len(text.split())

def compute_sentiment(text: str) -> float:
    try:
        return TextBlob(text).sentiment.polarity
    except Exception:
        return 0.0

def scrape_esana():
    news_items = []
    try:
        resp = requests.get(ESANA_API, timeout=10)
        resp.raise_for_status()
    except Exception as e:
        print("Error fetching Esana API:", e)
        return news_items

    data = resp.json()
    posts = data.get("Posts", [])

    for post in posts:
        # Build description: join all text blocks
        content_blocks = post.get("content", [])
        texts = []
        for block in content_blocks:
            if block.get("type") == "text":
                # prefer English if available
                txt = block.get("data_en") or block.get("data") or ""
                texts.append(txt.strip())
        description = "\n".join(texts).strip()
        if not description:
            # fallback: use title
            description = post.get("title_en") or post.get("title") or ""

        # published datetime
        published = post.get("published")  # e.g. "2025-12-07 09:04:32"
        try:
            dt = datetime.strptime(published, "%Y-%m-%d %H:%M:%S")
            date_str = dt.strftime("%Y-%m-%d")
            time_str = dt.strftime("%H:%M")
        except Exception:
            # fallback to now
            now = datetime.now()
            date_str = now.strftime("%Y-%m-%d")
            time_str = now.strftime("%H:%M")

        # build news item dict
        item = {
            "title": post.get("title_en") or post.get("title") or "",
            "description": description,
            "date": date_str,
            "time": time_str,
            "source": "Esana",
            "category": None,
            "url": post.get("link"),
            "word_count": compute_word_count(description),
            "language": "en" if post.get("title_en") else "si",
            "sentiment": compute_sentiment(description)
        }

        news_items.append(item)

    return news_items

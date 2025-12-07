import requests
from datetime import datetime
from textblob import TextBlob
from langdetect import detect

BASE_URL = "https://sri-lanka-latest-news.p.rapidapi.com/articles/"

SOURCES = ["newsfirst", "newswire", "sirasa", "dailymirror", "ft", "island"]

HEADERS = {
    "x-rapidapi-key": "98937618e3msh4818f8c70148adap1eefb7jsn6dedcd5dfc01",
    "x-rapidapi-host": "sri-lanka-latest-news.p.rapidapi.com"
}


def compute_word_count(text: str) -> int:
    return len(text.split())


def compute_sentiment(text: str) -> float:
    try:
        return TextBlob(text).sentiment.polarity
    except:
        return 0.0


def detect_language(text: str) -> str:
    try:
        return detect(text)
    except:
        return "unknown"


def parse_datetime(date_str: str):
    """Return current date/time if not provided."""
    now = datetime.now()
    return now.strftime("%Y-%m-%d"), now.strftime("%H:%M")


def scrape_rapidapi_news():
    """Scrape all sources from RapidAPI Sri Lanka news (minimal fields)."""
    all_news = []

    for source in SOURCES:
        url = f"{BASE_URL}{source}"
        try:
            res = requests.get(url, headers=HEADERS, timeout=10)
            res.raise_for_status()
            data = res.json()

            for post in data:
                title = post.get("title", "").strip()
                if not title:
                    continue
                description = title  # no separate description in this API
                date_str, time_str = parse_datetime("")
                all_news.append({
                    "title": title,
                    "description": description,
                    "date": date_str,
                    "time": time_str,
                    "source": post.get("source", source).capitalize(),
                    "category": "General",
                    "url": post.get("url"),
                    "word_count": compute_word_count(description),
                    "language": detect_language(description),
                    "sentiment": compute_sentiment(description),
                })
            print(f"{source} fetched: {len(data)} articles")

        except requests.exceptions.RequestException as e:
            print(f"❌ Error fetching {source}: {e}")

    return all_news


if __name__ == "__main__":
    news = scrape_rapidapi_news()
    print(f"Total RapidAPI news fetched: {len(news)}")
    for item in news[:5]:
        print(item["title"], item["date"], item["source"])

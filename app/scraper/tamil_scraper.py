import requests
from bs4 import BeautifulSoup
from textblob import TextBlob
from datetime import datetime
from urllib.parse import urljoin
from app.crud import create_tamil_news_item
from app.schemas import TamilNewsItemCreate

# -------------------------
# Helper functions
# -------------------------
def compute_word_count(text: str) -> int:
    return len(text.split())

def compute_sentiment(text: str) -> float:
    try:
        return TextBlob(text).sentiment.polarity
    except:
        return 0.0

def parse_datetime(date_text: str):
    try:
        date_text = date_text.replace('"', '').strip()
        parts = date_text.split("_")
        date_part = parts[0].strip()
        time_part = parts[1].strip() if len(parts) > 1 else "00:00"
        dt = datetime.strptime(f"{date_part} {time_part}", "%b %d, %Y %H:%M")
        return dt.strftime("%Y-%m-%d"), dt.strftime("%H:%M")
    except:
        now = datetime.now()
        return now.strftime("%Y-%m-%d"), now.strftime("%H:%M")

# -------------------------
# URLs and category mapping (Astrology removed)
# -------------------------
BASE_URLS = {
    "news": "https://adaderanatamil.lk/categories/breakingnews",
    "business": "https://adaderanatamil.lk/categories/biz",
    "cinema": "https://adaderanatamil.lk/categories/cinema",
    "variety": "https://adaderanatamil.lk/categories/gossips"
}

CATEGORY_TAMIL = {
    "news": "செய்திகள்",
    "business": "வணிகம்",
    "cinema": "சினிமா",
    "variety": "பல்சுவை"
}

# -------------------------
# Scraper function
# -------------------------
def scrape_tamil(category: str, pages=1):
    news_items = []
    seen = set()
    base_url = BASE_URLS[category]

    for page in range(1, pages + 1):
        url = f"{base_url}?page={page}" if pages > 1 else base_url
        res = requests.get(url)
        soup = BeautifulSoup(res.text, "html.parser")

        articles = soup.select("div.mt-4 a")  # each news block
        for article in articles:
            title_tag = article.select_one("p.text-lg")
            desc_tag = article.select_one("p.text-xs")
            date_tag = article.select_one("p.text-grey-dateit, p.text-grey-datet")
            img_tag = article.select_one("img")

            if not title_tag:
                continue

            title = title_tag.get_text(strip=True)
            description = desc_tag.get_text(strip=True) if desc_tag else title
            news_url = urljoin(base_url, article['href'])
            thumbnail_url = img_tag['src'] if img_tag else None
            date_str, time_str = parse_datetime(date_tag.get_text(strip=True)) if date_tag else parse_datetime("")

            key = (title, description)
            if key in seen:
                continue
            seen.add(key)

            news_items.append({
                "title": title,
                "description": description,
                "date": date_str,
                "time": time_str,
                "source": "AdaDerana Tamil",
                "category": CATEGORY_TAMIL.get(category, category),
                "url": news_url,
                "word_count": compute_word_count(description),
                "language": "ta",
                "sentiment": compute_sentiment(description),
                "thumbnail_url": thumbnail_url,
                "comments_count": 0
            })

    return news_items

# -------------------------
# Save to DB (using CRUD function for PostgreSQL)
# -------------------------
def save_to_db(news_items):
    """Save Tamil news items to PostgreSQL using the CRUD function."""
    saved_count = 0
    for item in news_items:
        try:
            news_item = TamilNewsItemCreate(**item)
            create_tamil_news_item(news_item)
            saved_count += 1
        except Exception as e:
            print(f"❌ Failed to save Tamil news item: {item.get('title', 'Unknown')}, Error: {e}")
    return saved_count

# -------------------------
# Run scraper
# -------------------------
def run_scraper():
    """Scrape Tamil news and return the items (for integration with main scraper)."""
    all_news = []
    for category in BASE_URLS.keys():
        all_news.extend(scrape_tamil(category, pages=3))
    return all_news

# -------------------------
# Standalone runner (for direct execution)
# -------------------------
def run_scraper_and_save():
    """Run scraper and save to database directly."""
    all_news = run_scraper()
    saved_count = save_to_db(all_news)
    print(f"Total Tamil articles scraped: {len(all_news)}, saved: {saved_count}")
    return all_news

if __name__ == "__main__":
    run_scraper_and_save()

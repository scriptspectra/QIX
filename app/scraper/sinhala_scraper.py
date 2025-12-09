from sqlmodel import Session, select
from app.db import SinhalaNewsItem, engine
from app.crud import create_sinhala_news_item
from app.schemas import SinhalaNewsItemCreate
from datetime import datetime
from urllib.parse import urljoin
import requests
from bs4 import BeautifulSoup
from textblob import TextBlob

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
        date_text = " ".join(date_text.split())
        dt = datetime.strptime(date_text, "%B %d, %Y %I:%M %p")
        return dt.strftime("%Y-%m-%d"), dt.strftime("%H:%M")
    except:
        now = datetime.now()
        return now.strftime("%Y-%m-%d"), now.strftime("%H:%M")

def extract_comments_count(text: str) -> int:
    try:
        return int("".join(filter(str.isdigit, text)))
    except:
        return 0

# -------------------------
# Sinhala news URLs and category mapping
# -------------------------
BASE_URLS = {
    "hot": "https://sinhala.adaderana.lk/sinhala-hot-news.php",
    "business": "http://biz.adaderana.lk/",
    "other": "https://sinhala.adaderana.lk/other-news.php?sid=45",
    "sports": "https://sinhala.adaderana.lk/other-news.php?sid=39",
}

CATEGORY_SINHALA = {
    "hot": "උණුසුම් පුවත්",
    "business": "ව්‍යාපාරික පුවත්",
    "other": "වෙනත් පුවත්",
    "sports": "ක්‍රීඩා පුවත්"
}

# -------------------------
# Scraper function
# -------------------------
def scrape_sinhala(category: str, pages=1):
    news_items = []
    seen = set()  # for deduplication
    base_url = BASE_URLS[category]

    for page in range(1, pages + 1):
        url = f"{base_url}?pageno={page}" if category in ["hot", "business", "sports"] else base_url
        res = requests.get(url)
        soup = BeautifulSoup(res.text, "html.parser")

        if category in ["hot", "other", "sports"]:
            articles = soup.select("div.news-story")
            for article in articles:
                title_tag = article.select_one("div.story-text h2 a")
                if not title_tag:
                    continue
                title = title_tag.get_text(strip=True)
                news_url = urljoin(base_url, title_tag['href'])
                description_tag = article.select_one("div.story-text p")
                description = description_tag.get_text(strip=True) if description_tag else title
                date_span = article.select_one("div.comments span")
                date_str, time_str = parse_datetime(date_span.get_text(strip=True)) if date_span else parse_datetime("")
                thumbnail_tag = article.select_one("div.thumb-image img")
                thumbnail_url = thumbnail_tag['src'] if thumbnail_tag else None
                comments_tag = article.select_one("div.comments a")
                comments_count = extract_comments_count(comments_tag.get_text(strip=True)) if comments_tag else 0

                key = (title, description)
                if key in seen:
                    continue
                seen.add(key)

                news_items.append({
                    "title": title,
                    "description": description,
                    "date": date_str,
                    "time": time_str,
                    "source": "AdaDerana Sinhala",
                    "category": CATEGORY_SINHALA.get(category, category),
                    "url": news_url,
                    "word_count": compute_word_count(description),
                    "language": "si",
                    "sentiment": compute_sentiment(description),
                    "thumbnail_url": thumbnail_url,
                    "comments_count": comments_count
                })

        elif category == "business":
            articles = soup.select("div.col-lg-12.business-summary")
            for article in articles:
                title_tag = article.select_one("h3 a") or article.select_one("h3")
                if not title_tag:
                    continue
                title = title_tag.get_text(strip=True)
                news_url_tag = article.select_one("div.col-lg-4.thumb-image a")
                news_url = news_url_tag['href'] if news_url_tag else url
                description_tag = article.select_one("p")
                description = description_tag.get_text(strip=True) if description_tag else title
                date_span = article.select_one("div.comments-business span")
                date_str, time_str = parse_datetime(date_span.get_text(strip=True)) if date_span else parse_datetime("")
                thumbnail_tag = article.select_one("div.col-lg-4.thumb-image img")
                thumbnail_url = thumbnail_tag['src'] if thumbnail_tag else None
                comments_tag = article.select_one("div.comments-business a")
                comments_count = extract_comments_count(comments_tag.get_text(strip=True)) if comments_tag else 0

                key = (title, description)
                if key in seen:
                    continue
                seen.add(key)

                news_items.append({
                    "title": title,
                    "description": description,
                    "date": date_str,
                    "time": time_str,
                    "source": "AdaDerana Business Sinhala",
                    "category": CATEGORY_SINHALA.get(category, category),
                    "url": news_url,
                    "word_count": compute_word_count(description),
                    "language": "si",
                    "sentiment": compute_sentiment(description),
                    "thumbnail_url": thumbnail_url,
                    "comments_count": comments_count
                })

    return news_items

# -------------------------
# Save to DB (using CRUD function for PostgreSQL)
# -------------------------
def save_to_db(news_items):
    """Save Sinhala news items to PostgreSQL using the CRUD function."""
    saved_count = 0
    for item in news_items:
        try:
            news_item = SinhalaNewsItemCreate(**item)
            create_sinhala_news_item(news_item)
            saved_count += 1
        except Exception as e:
            print(f"❌ Failed to save Sinhala news item: {item.get('title', 'Unknown')}, Error: {e}")
    return saved_count

# -------------------------
# Run scraper
# -------------------------
def run_scraper():
    """Scrape Sinhala news and return the items (for integration with main scraper)."""
    all_news = []
    for category in BASE_URLS.keys():
        all_news.extend(scrape_sinhala(category, pages=5))
    return all_news

# -------------------------
# Standalone runner (for direct execution)
# -------------------------
def run_scraper_and_save():
    """Run scraper and save to database directly."""
    all_news = run_scraper()
    saved_count = save_to_db(all_news)
    print(f"Total Sinhala articles scraped: {len(all_news)}, saved: {saved_count}")
    return all_news

if __name__ == "__main__":
    run_scraper_and_save()
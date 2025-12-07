# temp_test_insert_all.py

from app.scraper.adaderana_scraper import scrape_news as scrape_adaderana
from app.scraper.esana_scraper import scrape_esana
from app.scraper.rapid_api import scrape_rapidapi_news
from app.schemas import NewsItemCreate
from app.crud import create_news_item

def test_insert_news():
    # --- Adaderana ---
    try:
        ada_news = scrape_adaderana()
        print(f"Fetched {len(ada_news)} articles from Adaderana")
        for news in ada_news[:5]:
            item = NewsItemCreate(**news)
            create_news_item(item)
            print(f"[Adaderana] Inserted: {news['title']}")
    except Exception as e:
        print(f"❌ Adaderana scraping/insert error: {e}")

    # --- Esana / Helakuru ---
    try:
        esana_news = scrape_esana()
        print(f"Fetched {len(esana_news)} articles from Esana")
        for news in esana_news[:5]:
            item = NewsItemCreate(**news)
            create_news_item(item)
            print(f"[Esana] Inserted: {news['title']}")
    except Exception as e:
        print(f"❌ Esana scraping/insert error: {e}")

    # --- RapidAPI news ---
    try:
        rapid_news = scrape_rapidapi_news()
        print(f"Fetched {len(rapid_news)} articles from RapidAPI sources")
        for news in rapid_news[:5]:
            item = NewsItemCreate(**news)
            create_news_item(item)
            print(f"[RapidAPI] Inserted: {news['title']}")
    except Exception as e:
        print(f"❌ RapidAPI scraping/insert error: {e}")

if __name__ == "__main__":
    test_insert_news()

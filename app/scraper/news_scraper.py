import time
from ..crud import create_news_item
from ..schemas import NewsItemCreate
from .adaderana_scraper import scrape_news as scrape_adaderana
from .esana_scraper import scrape_esana
from .rapid_api import scrape_rapidapi_news
from ..config import SCRAPE_INTERVAL_MINUTES


def run_scraper():
    """Continuously scrape all news sources every SCRAPE_INTERVAL_MINUTES."""

    while True:
        try:
            all_news = []

            # --- Adaderana ---
            try:
                ada_news = scrape_adaderana()
                print(f"Adaderana fetched: {len(ada_news)} articles")
                all_news.extend(ada_news)
            except Exception as e:
                print(f"❌ Adaderana scraping error: {e}")

            # --- Esana / Helakuru ---
            try:
                esana_news = scrape_esana()
                print(f"Esana fetched: {len(esana_news)} articles")
                all_news.extend(esana_news)
            except Exception as e:
                print(f"❌ Esana scraping error: {e}")

            # --- RapidAPI Sri Lanka News ---
            try:
                rapid_news = scrape_rapidapi_news()
                print(f"RapidAPI news fetched: {len(rapid_news)} articles")
                all_news.extend(rapid_news)
            except Exception as e:
                print(f"❌ RapidAPI scraping error: {e}")

            # --- INSERT TO DATABASE ---
            inserted = 0
            for news in all_news:
                try:
                    item = NewsItemCreate(**news)
                    create_news_item(item)
                    inserted += 1
                except Exception as e:
                    print(f"❌ DB insert error: {e}")

            print(f"✅ Cycle complete — {inserted} news items processed.")

        except Exception as e:
            print(f"❌ Scraper cycle failed: {e}")

        print(f"⏳ Waiting {SCRAPE_INTERVAL_MINUTES} minutes...\n")
        time.sleep(SCRAPE_INTERVAL_MINUTES * 60)

import time
from ..crud import create_news_item, create_sinhala_news_item, create_tamil_news_item
from ..schemas import NewsItemCreate, SinhalaNewsItemCreate, TamilNewsItemCreate
from .adaderana_scraper import scrape_news as scrape_adaderana
from .esana_scraper import scrape_esana
from .rapid_api import scrape_rapidapi_news
from .sinhala_scraper import run_scraper as scrape_sinhala_news  # Import Sinhala scraper
from .tamil_scraper import run_scraper as scrape_tamil_news  # Import Tamil scraper
from ..config import SCRAPE_INTERVAL_MINUTES


def run_scraper():
    """Continuously scrape all news sources every SCRAPE_INTERVAL_MINUTES."""

    while True:
        try:
            all_news = []
            all_sinhala_news = []
            all_tamil_news = []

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

            # --- Sinhala News ---
            try:
                sinhala_news = scrape_sinhala_news()  # This will run your Sinhala scraper
                print(f"Sinhala fetched: {len(sinhala_news)} articles")
                all_sinhala_news.extend(sinhala_news)
            except Exception as e:
                print(f"❌ Sinhala scraping error: {e}")

            # --- Tamil News ---
            try:
                tamil_news = scrape_tamil_news()  # This will run your Tamil scraper
                print(f"Tamil fetched: {len(tamil_news)} articles")
                all_tamil_news.extend(tamil_news)
            except Exception as e:
                print(f"❌ Tamil scraping error: {e}")

            # --- INSERT ENGLISH/GENERAL NEWS TO DATABASE ---
            inserted = 0
            for news in all_news:
                try:
                    item = NewsItemCreate(**news)
                    create_news_item(item)
                    inserted += 1
                except Exception as e:
                    print(f"❌ DB insert error (general news): {e}")

            # --- INSERT SINHALA NEWS TO DATABASE ---
            inserted_sinhala = 0
            for news in all_sinhala_news:
                try:
                    item = SinhalaNewsItemCreate(**news)
                    create_sinhala_news_item(item)
                    inserted_sinhala += 1
                except Exception as e:
                    print(f"❌ DB insert error (Sinhala news): {e}")

            # --- INSERT TAMIL NEWS TO DATABASE ---
            inserted_tamil = 0
            for news in all_tamil_news:
                try:
                    item = TamilNewsItemCreate(**news)
                    create_tamil_news_item(item)
                    inserted_tamil += 1
                except Exception as e:
                    print(f"❌ DB insert error (Tamil news): {e}")

            print(f"✅ Cycle complete — {inserted} general news, {inserted_sinhala} Sinhala news, {inserted_tamil} Tamil news processed.")

        except Exception as e:
            print(f"❌ Scraper cycle failed: {e}")

        print(f"⏳ Waiting {SCRAPE_INTERVAL_MINUTES} minutes...\n")
        time.sleep(SCRAPE_INTERVAL_MINUTES * 60)

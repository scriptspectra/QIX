# temp_test_insert_all.py

from app.scraper.adaderana_scraper import scrape_news as scrape_adaderana
from app.scraper.esana_scraper import scrape_esana
from app.scraper.rapid_api import scrape_rapidapi_news
from app.scraper.sinhala_scraper import run_scraper as scrape_sinhala_news
from app.scraper.tamil_scraper import run_scraper as scrape_tamil_news  # Import Tamil scraper
from app.schemas import NewsItemCreate, SinhalaNewsItemCreate, TamilNewsItemCreate
from app.crud import create_news_item, create_sinhala_news_item, create_tamil_news_item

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

    # --- Sinhala news ---
    try:
        sinhala_news = scrape_sinhala_news()
        print(f"Fetched {len(sinhala_news)} articles from Sinhala AdaDerana")
        for news in sinhala_news[:5]:
            item = SinhalaNewsItemCreate(**news)
            create_sinhala_news_item(item)
            print(f"[Sinhala] Inserted: {news['title']}")
    except Exception as e:
        print(f"❌ Sinhala scraping/insert error: {e}")

    # --- Tamil news ---
    try:
        tamil_news = scrape_tamil_news()
        print(f"Fetched {len(tamil_news)} articles from Tamil AdaDerana")
        for news in tamil_news[:5]:
            item = TamilNewsItemCreate(**news)
            create_tamil_news_item(item)
            print(f"[Tamil] Inserted: {news['title']}")
    except Exception as e:
        print(f"❌ Tamil scraping/insert error: {e}")
        import traceback
        traceback.print_exc()

if __name__ == "__main__":
    test_insert_news()

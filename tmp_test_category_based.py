"""
Test script for category_keyword_engine.py using real DB data.
Fetches recent news from the database, processes them, and exports dashboard JSON.
"""

from datetime import datetime, timedelta, timezone
from app.nlp.category_based_nlp import load_news_from_db, process_news, export_dashboard_json

# -------------------------
# Fetch recent news from database
# -------------------------
try:
    # Load news from last 24 hours (timezone-aware)
    news_24h = load_news_from_db(since=datetime.now(timezone.utc) - timedelta(hours=24))
    print(f"[Test] Fetched {len(news_24h)} news items from DB.")
except Exception as e:
    print("[Test] Failed to fetch news from DB:", e)
    news_24h = []

# -------------------------
# Process news items
# -------------------------
if news_24h:
    print("[Test] Processing news items...")
    results = process_news(news_24h)

    # -------------------------
    # Print summary info
    # -------------------------
    print(f"[Test] Processed {len(news_24h)} items.")
    print("[Test] Cluster names:", results.get("cluster_names", {}))
    print("[Test] Category scores:", results.get("category_scores", {}))
    print("[Test] Hot keywords per category:")
    for cat, kws in results.get("hot_keywords_per_category", {}).items():
        print(f"  {cat}: {kws}")

    # -------------------------
    # Export dashboard JSON
    # -------------------------
    export_dashboard_json()  # no arguments
    print("[Test] Dashboard JSON exported successfully.")
else:
    print("[Test] No news items found to process.")

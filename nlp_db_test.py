# tmp_test_nlp_db_dashboard.py
from datetime import datetime, timedelta
from app.nlp.nlp import (
    process_news,
    load_news_from_db,
    news_items,
    news_embeddings,
    export_dashboard_json
)

# -------------------------
# Clear previous embeddings/state
# -------------------------
news_items.clear()
news_embeddings.clear()

# -------------------------
# Load last 24 hours of news from your DB
# -------------------------
since_time = datetime.utcnow() - timedelta(hours=24)
news = load_news_from_db(since=since_time)
print(f"📰 Loaded {len(news)} news items from DB since {since_time.isoformat()}")

if not news:
    print("⚠️ No news items found in DB. Add some and rerun.")
else:
    # -------------------------
    # Run full pipeline
    # -------------------------
    print("🚀 Running NLP + Hotkeys pipeline on DB news...")
    results = process_news(news)

    # -------------------------
    # Export to dashboard.json
    # -------------------------
    export_dashboard_json(results)

    # -------------------------
    # Print summary outputs
    # -------------------------
    print("\n--- CLUSTERS ---")
    for cid, items in results.get("clusters", {}).items():
        print(f"Cluster {cid}: {[it['title'] for it in items]}")

    print("\n--- CLUSTER KEYWORDS ---")
    for cid, kws in results.get("cluster_keywords", {}).items():
        print(f"Cluster {cid}: {kws}")

    print("\n--- HOT KEYWORDS PER CATEGORY ---")
    for cat, kws in results.get("hot_keywords_per_category", {}).items():
        print(f"{cat}: {kws}")

    print("\n--- CATEGORY SCORES ---")
    for cat, score in results.get("category_scores", {}).items():
        print(f"{cat}: {score}")

    print("\n--- ANOMALIES ---")
    print(results.get("anomalies", []))

    print("\n✅ DB test pipeline completed successfully.")
    print(f"📊 Dashboard JSON exported to 'dashboard.json'.")

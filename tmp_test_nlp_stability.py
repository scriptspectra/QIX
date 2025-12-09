# temp_test_nlp.py
"""
Quick smoke-test for professional_news_trends_hotkeys_fixed.py

Run from venv:
(venv) python temp_test_nlp.py
"""

import pprint
import os
import sys
from datetime import datetime, timedelta

# Adjust import path if file lives in app/nlp/ or similar.
# Example if your file is in current directory:
from professional_news_trends_hotkeys_fixed import (
    load_embeddings, load_news_from_db, process_news,
    rebuild_index_from_items, reindex_from_db,
    add_to_index, news_embeddings, news_items, get_english_stopwords
)

pp = pprint.PrettyPrinter(indent=2)

def main():
    print("[test] ensure NLTK stopwords load (cached):")
    sw = get_english_stopwords()
    print("  sample english stopwords:", list(sw)[:8])

    print("\n[test] load embeddings (from disk if present):")
    load_embeddings()
    print("  current embeddings count:", len(news_embeddings))

    # Minimal sample data
    sample_news = [
        {"title": "Fuel prices surge across Colombo", "description": "Government announces new fuel price hike", "source":"test", "category":"fuel", "timestamp": datetime.utcnow().isoformat()},
        {"title": "Petrol lines at petrol stations", "description": "Long queues after price announcement", "source":"test", "category":"fuel", "timestamp": datetime.utcnow().isoformat()},
        {"title": "Heavy rains expected tomorrow", "description": "Meteorology department warns of storms", "source":"test", "category":"weather", "timestamp": datetime.utcnow().isoformat()},
    ]

    print("\n[test] Processing sample news via process_news():")
    res = process_news(sample_news)
    print("  payload keys:", list(res.keys()))
    if "clusters" in res:
        print("  clusters summary:")
        pp.pprint({k: len(v) for k,v in res.get("clusters", {}).items()})

    # Check embedding persistence updated
    print("\n[test] after processing, embeddings count:", len(news_embeddings))
    print("news_items sample (indexes):")
    for i, it in enumerate(news_items[-5:]):
        print(f"  - [{len(news_items)-5 + i}] {it.get('title')[:60]}")

    print("\n[test] All done. If you see clusters and embeddings increased, basic flows work.")

if __name__ == "__main__":
    main()

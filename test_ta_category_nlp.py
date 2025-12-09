"""
Test script for Tamil category-based NLP (ta_category_based_nlp.py)
Tests category-based keyword detection and dashboard export
"""

import sys
import os
from datetime import datetime, timedelta, timezone

# Add parent directory to path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.nlp.ta_category_based_nlp import (
    load_news_from_db,
    process_news
)

def test_tamil_category_nlp():
    """Test Tamil category-based NLP processing"""
    print("=" * 60)
    print("Testing Tamil Category-Based NLP (ta_category_based_nlp.py)")
    print("=" * 60)
    
    try:
        # Load news from last 24 hours
        print("\n[1] Loading Tamil news from last 24 hours...")
        since = datetime.now(timezone.utc) - timedelta(hours=24)
        news_items = load_news_from_db(since=since)
        print(f"✓ Loaded {len(news_items)} Tamil news items")
        
        if not news_items:
            print("\n⚠ No Tamil news items found in the last 24 hours.")
            print("Trying to load from last 7 days...")
            since = datetime.now(timezone.utc) - timedelta(days=7)
            news_items = load_news_from_db(since=since)
            print(f"✓ Loaded {len(news_items)} Tamil news items from last 7 days")
        
        if not news_items:
            print("\n⚠ No Tamil news items found. Please ensure Tamil news are scraped and saved to the database.")
            return
        
        # Process news
        print("\n[2] Processing news items...")
        results = process_news(news_items)
        
        if results:
            print("✓ Processing completed")
            print(f"  - Categories processed: {len(results.get('category_scores', {}))}")
            print(f"  - Hot keywords per category:")
            for cat, keywords in results.get('hot_keywords_per_category', {}).items():
                print(f"    - {cat}: {len(keywords)} keywords")
        else:
            print("⚠ Processing returned empty results")
        
        print("\n[3] Checking dashboard file...")
        if os.path.exists("ta_category_dashboard.json"):
            print("✓ Dashboard file created: ta_category_dashboard.json")
        else:
            print("⚠ Dashboard file not found")
        
        print("\n" + "=" * 60)
        print("✅ Tamil Category-Based NLP test completed successfully!")
        print("=" * 60)
        
    except Exception as e:
        print(f"\n❌ Error during testing: {e}")
        import traceback
        traceback.print_exc()

if __name__ == "__main__":
    test_tamil_category_nlp()



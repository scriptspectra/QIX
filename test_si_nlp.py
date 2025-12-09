"""
Test script for Sinhala NLP processing (si_nlp.py)
Tests loading news from DB, processing, and dashboard export
"""

import sys
import os
from datetime import datetime, timedelta

# Add parent directory to path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.nlp.si_nlp import (
    load_news_from_db,
    process_news,
    export_dashboard_json,
    reindex_from_db,
    load_embeddings
)

def test_sinhala_nlp():
    """Test Sinhala NLP processing pipeline"""
    print("=" * 60)
    print("Testing Sinhala NLP Processing (si_nlp.py)")
    print("=" * 60)
    
    try:
        # Load embeddings
        print("\n[1] Loading embeddings...")
        load_embeddings()
        print("✓ Embeddings loaded")
        
        # Load news from last 24 hours
        print("\n[2] Loading Sinhala news from last 24 hours...")
        since = datetime.utcnow() - timedelta(hours=24)
        news_items = load_news_from_db(since=since)
        print(f"✓ Loaded {len(news_items)} Sinhala news items")
        
        if not news_items:
            print("\n⚠ No Sinhala news items found in the last 24 hours.")
            print("Trying to load from last 7 days...")
            since = datetime.utcnow() - timedelta(days=7)
            news_items = load_news_from_db(since=since)
            print(f"✓ Loaded {len(news_items)} Sinhala news items from last 7 days")
        
        if not news_items:
            print("\n⚠ No Sinhala news items found. Please ensure Sinhala news are scraped and saved to the database.")
            return
        
        # Process news
        print("\n[3] Processing news items...")
        results = process_news(news_items)
        
        if results:
            print("✓ Processing completed")
            print(f"  - Clusters found: {len(results.get('cluster_names', {}))}")
            print(f"  - Categories: {len(results.get('category_scores', {}))}")
            print(f"  - Hot keywords tracked: {sum(len(v) for v in results.get('hot_keywords_per_category', {}).values())}")
        else:
            print("⚠ Processing returned empty results")
        
        # Export dashboard
        print("\n[4] Exporting dashboard...")
        export_dashboard_json(results)
        print("✓ Dashboard exported to si_dashboard.json")
        
        print("\n" + "=" * 60)
        print("✅ Sinhala NLP test completed successfully!")
        print("=" * 60)
        
    except Exception as e:
        print(f"\n❌ Error during testing: {e}")
        import traceback
        traceback.print_exc()

if __name__ == "__main__":
    test_sinhala_nlp()



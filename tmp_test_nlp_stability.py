# tmp_test_nlp_stability.py
import sys
import json
from datetime import datetime, timedelta

from sqlmodel import Session, select
from app.db import engine, NewsItem, StabilitySnapshot
from app.nlp.nlp import load_embeddings, process_news

# Pretty print utility
def p(obj):
    print(json.dumps(obj, indent=4, ensure_ascii=False))

print("\n==============================")
print("🧪 TEST: NLP + Stability Engine")
print("==============================\n")

# --------------------------
# 1. CONNECT TO DATABASE
# --------------------------
try:
    with Session(engine) as session:
        print("✓ Connected to DB successfully")
except Exception as e:
    print("❌ Failed to connect to DB:", e)
    sys.exit(1)

# --------------------------
# 2. LOAD NEWS FROM LAST 24 HOURS
# --------------------------
with Session(engine) as session:
    yesterday = datetime.utcnow() - timedelta(hours=24)
    stmt = select(NewsItem).where(NewsItem.date >= yesterday.date().isoformat())
    news = session.exec(stmt).all()

print(f"✓ Loaded {len(news)} news items from DB")
if len(news) == 0:
    print("⚠️ No news found — add some before testing!")
    sys.exit(0)

# Convert to dict format
news_dicts = []
for n in news:
    news_dicts.append({
        "title": n.title,
        "description": n.description,
        "source": n.source,
        "category": n.category or "uncategorized",
        "timestamp": f"{n.date}T{n.time}"
    })

# --------------------------
# 3. LOAD EXISTING EMBEDDINGS
# --------------------------
print("✓ Loading existing embeddings (if any)…")
load_embeddings()

# --------------------------
# 4. RUN NLP PIPELINE
# --------------------------
print("\n🚀 Running NLP pipeline…")
results = process_news(news_dicts)  # No batch_only argument needed

print("\n===== NLP RESULTS (Summary) =====")
p({
    "clusters_found": len(results.get("clusters", {})),
    "categories": list(results.get("category_scores", {}).keys()),
    "trending_keywords": results.get("trending_tf_per_category", {})
})

# --------------------------
# 5. SAVE A STABILITY SNAPSHOT
# --------------------------
snapshot = StabilitySnapshot(
    created_at=datetime.utcnow(),
    composite_score=sum(results.get("category_scores", {}).values()),
    category_scores=results.get("category_scores", {}),
    top_keywords=results.get("trending_tf_per_category", {}),
    total_items=len(news_dicts),
    last_snapshot_path="N/A"
)

with Session(engine) as session:
    session.add(snapshot)
    session.commit()
    session.refresh(snapshot)

print("\n✓ StabilitySnapshot saved to database!")
print("Snapshot ID:", snapshot.id)

print("\n===== FINAL SNAPSHOT JSON =====")
p({
    "created_at": snapshot.created_at.isoformat(),
    "composite_score": snapshot.composite_score,
    "category_scores": snapshot.category_scores,
    "top_keywords": snapshot.top_keywords,
    "total_items": snapshot.total_items
})

print("\n🎉 TEST COMPLETED SUCCESSFULLY\n")

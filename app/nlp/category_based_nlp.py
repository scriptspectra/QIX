"""
Category-based keyword detection engine
- Loads news items from DB (Postgres / SQLModel)
- Computes per-category keyword counts (TF)
- Tracks top keywords over time
- Exports to category_dashboard.json
"""

import json
import threading
import math
from collections import Counter, defaultdict, deque
from datetime import datetime, timedelta, timezone
import traceback
import re

# SQLModel / Postgres
from sqlmodel import Session, select

try:
    from app.db import NewsItem, engine
except Exception:
    NewsItem = None
    engine = None
    print("[Init] Warning: app.db.NewsItem or engine not found. DB functions will fail until configured.")

# -------------------------
# Config
# -------------------------
DASHBOARD_JSON = "category_dashboard.json"
HOT_TOP_N = 10
HOT_HISTORY_MAX = 96
HOT_HALF_LIFE_HOURS = 12.0
HOT_DECAY_LAMBDA = math.log(2) / (HOT_HALF_LIFE_HOURS * 3600.0)

# state
category_keyword_scores = defaultdict(dict)
category_keyword_history = defaultdict(lambda: defaultdict(lambda: deque(maxlen=HOT_HISTORY_MAX)))
state_lock = threading.RLock()

# -------------------------
# Helpers
# -------------------------
def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()

def _decay_scores(scores: dict, seconds_elapsed: float):
    if seconds_elapsed <= 0:
        return
    decay = math.exp(-HOT_DECAY_LAMBDA * seconds_elapsed)
    for k in list(scores.keys()):
        scores[k] *= decay
        if scores[k] < 1e-6:
            del scores[k]

# simple tokenizer
_TOKEN_RE = re.compile(r"[a-z0-9']{2,}", re.IGNORECASE)
STOPWORDS = set([
    "a","about","above","after","again","against","all","am","an","and","any",
    "are","as","at","be","because","been","before","being","below","between",
    "both","but","by","can","cannot","could","did","do","does","doing","down",
    "during","each","few","for","from","further","had","has","have","having",
    "he","her","here","hers","him","his","how","i","if","in","into","is","it",
    "its","me","more","most","my","no","nor","not","of","off","on","once","only",
    "or","other","our","out","over","own","same","she","so","some","such","than",
    "that","the","their","them","then","there","these","they","this","those","to",
    "too","under","until","up","very","was","we","were","what","when","where",
    "which","while","who","whom","why","with","would","you","your"
])

def tokenize(text: str):
    return [t.lower() for t in _TOKEN_RE.findall(text) if t.lower() not in STOPWORDS and len(t) > 2]

def _text_from_item(item: dict) -> str:
    return f"{item.get('title','')} {item.get('description','')}"

# -------------------------
# DB Loader
# -------------------------
def load_news_from_db(since: datetime = None):
    if engine is None or NewsItem is None:
        raise RuntimeError("Database engine or NewsItem model not configured.")
    with Session(engine) as session:
        stmt = select(NewsItem)
        if since:
            if hasattr(NewsItem, "timestamp"):
                stmt = stmt.where(NewsItem.timestamp >= since)
            elif hasattr(NewsItem, "datetime"):
                stmt = stmt.where(NewsItem.datetime >= since)
        rows = session.exec(stmt).all()
    items = []
    for row in rows:
        items.append({
            "title": getattr(row,"title","") or "",
            "description": getattr(row,"description","") or "",
            "category": getattr(row,"category","uncategorized") or "uncategorized",
            "timestamp": getattr(row,"timestamp", getattr(row,"datetime", now_iso()))
        })
    return items

# -------------------------
# Hot keyword scoring
# -------------------------
def update_hot_keyword_scores(items: list):
    now = datetime.now(timezone.utc)
    if not hasattr(update_hot_keyword_scores, "last_update"):
        update_hot_keyword_scores.last_update = now
    elapsed = (now - update_hot_keyword_scores.last_update).total_seconds()

    # decay all categories
    for cat, scores in category_keyword_scores.items():
        _decay_scores(scores, elapsed)

    for item in items:
        cat = item.get("category","uncategorized")
        txt = _text_from_item(item)
        tokens = tokenize(txt)
        counter = Counter(tokens)
        for tok, cnt in counter.items():
            category_keyword_scores[cat][tok] = category_keyword_scores[cat].get(tok, 0.0) + float(cnt)

    # update history
    for cat, scores in category_keyword_scores.items():
        hist_map = category_keyword_history[cat]
        top_tokens = sorted(scores.items(), key=lambda x:x[1], reverse=True)[:HOT_TOP_N]
        for tok, score in top_tokens:
            hist_map[tok].append({"timestamp": now.isoformat(), "score": round(score,6)})

    update_hot_keyword_scores.last_update = now

# -------------------------
# Dashboard export
# -------------------------
def export_dashboard_json():
    payload = {}
    for cat, scores in category_keyword_scores.items():
        top_tokens = sorted(scores.items(), key=lambda x:x[1], reverse=True)[:HOT_TOP_N]
        payload[cat] = {
            "top_keywords": [{"token": t, "score": round(s,6)} for t,s in top_tokens],
            "history": {tok:list(hist) for tok,hist in category_keyword_history[cat].items()}
        }
    try:
        with open(DASHBOARD_JSON, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, indent=2)
        print(f"[Dashboard] exported to {DASHBOARD_JSON} at {now_iso()}")
    except Exception as e:
        print("[Dashboard] export failed:", e)
        traceback.print_exc()

# -------------------------
# Main pipeline
# -------------------------
def process_news(items: list):
    """
    Processes news items, updates keyword scores and history, exports dashboard,
    and returns a summary dictionary.
    """
    if not items:
        return {
            "cluster_names": {},
            "category_scores": {},
            "hot_keywords_per_category": {}
        }
    with state_lock:
        update_hot_keyword_scores(items)
        export_dashboard_json()
    
    # Prepare summary results
    results = {
        "cluster_names": {},  # placeholder for clustering if available
        "category_scores": {cat: len(scores) for cat, scores in category_keyword_scores.items()},
        "hot_keywords_per_category": {
            cat: sorted(scores.items(), key=lambda x:x[1], reverse=True)[:HOT_TOP_N]
            for cat, scores in category_keyword_scores.items()
        }
    }
    return results

# -------------------------
# CLI / Live run
# -------------------------
if __name__ == "__main__":
    print("[Startup] loading news from last 24h")
    try:
        items = load_news_from_db(since=datetime.now(timezone.utc)-timedelta(hours=24))
        print(f"[Startup] loaded {len(items)} items")
        results = process_news(items)
        print("[Startup] Processed news. Summary:")
        print("Category scores:", results.get("category_scores", {}))
        print("Hot keywords per category:", results.get("hot_keywords_per_category", {}))
    except Exception as e:
        print("[Startup] failed:", e)

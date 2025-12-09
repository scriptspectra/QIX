"""
Category-based keyword detection engine for Tamil news
- Loads news items from DB (Postgres / SQLModel) - TamilNewsItem
- Computes per-category keyword counts (TF)
- Tracks top keywords over time
- Exports to ta_category_dashboard.json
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
    from app.db import TamilNewsItem, engine
except Exception:
    TamilNewsItem = None
    engine = None
    print("[Init] Warning: app.db.TamilNewsItem or engine not found. DB functions will fail until configured.")

# -------------------------
# Config - Tamil specific
# -------------------------
DASHBOARD_JSON = "ta_category_dashboard.json"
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

# Tamil Unicode range: U+0B80–U+0BFF
# Tamil stopwords - common Tamil words
TAMIL_STOPWORDS = set([
    # Common particles and conjunctions
    "மற்றும்", "மேலும்", "ஆனால்", "எனினும்", "எனவே", "அதனால்", "என்று", "என", "ஆக", "என்பது",
    # Pronouns
    "அவன்", "அவள்", "அவர்கள்", "நாங்கள்", "நீங்கள்", "நான்", "நாம்", "அவனது", "அவளது", "அவர்களது",
    # Common verbs (present tense forms)
    "ஆகும்", "ஆனது", "செய்கிறது", "செய்கிறார்", "செய்தார்", "செய்தது", "கொடுக்கிறது", "கொடுத்தது",
    "பெறுகிறது", "பெற்றது", "வருகிறது", "வந்தது", "போகிறது", "போனது",
    # Common adjectives/adverbs
    "பெரிய", "சிறிய", "புதிய", "பழைய", "நல்ல", "கெட்ட", "முக்கியமான", "சிறப்பு",
    # Common nouns (frequent but not meaningful)
    "விஷயம்", "காரியம்", "நேரம்", "நாள்", "வருடம்", "மாதம்", "வழி", "காரணம்", "விவரம்",
    # Time/place indicators
    "இங்கே", "அங்கே", "இங்கு", "அங்கு", "இந்த", "அந்த", "இது", "அது", "இன்று", "நேற்று", "நாளை",
    # Numbers (common)
    "ஒன்று", "இரண்டு", "மூன்று", "நான்கு", "ஐந்து", "ஆறு", "ஏழு", "எட்டு", "ஒன்பது", "பத்து",
    # Common question words
    "என்ன", "யார்", "எங்கே", "எப்போது", "எப்படி", "எப்படியான", "ஏன்", "எதற்கு",
    # Common prepositions
    "உள்ளே", "வெளியே", "மேலே", "கீழே", "முன்னால்", "பின்னால்", "அருகில்", "சொந்தம்",
    # English words commonly used in Tamil news
    "sri", "lanka", "lk", "adaderana", "media", "news", "president", "minister"
])

# Regex for Tamil Unicode (U+0B80–U+0BFF) + English + numbers
_TOKEN_RE = re.compile(r"[\u0B80-\u0BFFa-zA-Z0-9]+", re.UNICODE)

def tokenize(text: str):
    # Don't lowercase Tamil text - preserve Unicode characters
    tokens = _TOKEN_RE.findall(text)
    return [t for t in tokens if t not in TAMIL_STOPWORDS and len(t) > 1]

def _text_from_item(item: dict) -> str:
    return f"{item.get('title','')} {item.get('description','')}"

# -------------------------
# DB Loader - TamilNewsItem
# -------------------------
def load_news_from_db(since: datetime = None):
    if engine is None or TamilNewsItem is None:
        raise RuntimeError("Database engine or TamilNewsItem model not configured.")
    with Session(engine) as session:
        stmt = select(TamilNewsItem)
        if since:
            if hasattr(TamilNewsItem, "timestamp"):
                stmt = stmt.where(TamilNewsItem.timestamp >= since)
            elif hasattr(TamilNewsItem, "datetime"):
                stmt = stmt.where(TamilNewsItem.datetime >= since)
            else:
                since_date_str = since.date().isoformat()
                stmt = stmt.where(TamilNewsItem.date >= since_date_str)
        rows = session.exec(stmt).all()
    items = []
    for row in rows:
        try:
            if getattr(row, "datetime", None):
                ts = row.datetime.isoformat()
            elif getattr(row, "timestamp", None):
                ts = row.timestamp.isoformat()
            else:
                ts = f"{getattr(row,'date','')}T{getattr(row,'time','')}"
        except Exception:
            ts = now_iso()
        items.append({
            "title": getattr(row,"title","") or "",
            "description": getattr(row,"description","") or "",
            "category": getattr(row,"category","uncategorized") or "uncategorized",
            "timestamp": ts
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
        print(f"[Dashboard] exported Tamil category dashboard to {DASHBOARD_JSON} at {now_iso()}")
    except Exception as e:
        print("[Dashboard] export failed:", e)
        traceback.print_exc()

# -------------------------
# Main pipeline
# -------------------------
def process_news(items: list):
    """
    Processes Tamil news items, updates keyword scores and history, exports dashboard,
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
        "cluster_names": {},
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
    print("[Startup] loading Tamil news from last 24h")
    try:
        items = load_news_from_db(since=datetime.now(timezone.utc)-timedelta(hours=24))
        print(f"[Startup] loaded {len(items)} Tamil items")
        results = process_news(items)
        print("[Startup] Processed Tamil news. Summary:")
        print("Category scores:", results.get("category_scores", {}))
        print("Hot keywords per category:", results.get("hot_keywords_per_category", {}))
    except Exception as e:
        print("[Startup] failed:", e)
        traceback.print_exc()


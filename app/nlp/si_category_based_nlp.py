"""
Category-based keyword detection engine for Sinhala news
- Loads news items from DB (Postgres / SQLModel) - SinhalaNewsItem
- Computes per-category keyword counts (TF)
- Tracks top keywords over time
- Exports to si_category_dashboard.json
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
    from app.db import SinhalaNewsItem, engine
except Exception:
    SinhalaNewsItem = None
    engine = None
    print("[Init] Warning: app.db.SinhalaNewsItem or engine not found. DB functions will fail until configured.")

# -------------------------
# Config - Sinhala specific
# -------------------------
DASHBOARD_JSON = "si_category_dashboard.json"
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

# Sinhala Unicode range: U+0D80–U+0DFF
# Sinhala stopwords - common Sinhala words
SINHALA_STOPWORDS = set([
    # Common particles and conjunctions
    "සහ", "හා", "ද", "විසින්", "සමග", "සමඟ", "වෙනුවෙන්", "පිළිබඳ", "ගැන", "අතර", "මැද",
    # Pronouns
    "ඔහු", "ඇය", "ඔවුන්", "අප", "ඔබ", "මම", "ඔබලා", "අපි", "ඔවුන්ගේ", "ඇයගේ", "ඔහුගේ",
    # Common verbs (present tense forms)
    "වේ", "විය", "කරයි", "කරන", "කළ", "කර", "දෙයි", "දෙන", "දුන්", "ලබයි", "ලබන", "ලැබු",
    # Common adjectives/adverbs
    "වැඩි", "කුඩා", "විශාල", "නව", "පැරණි", "හොඳ", "නරක", "වැදගත්", "විශේෂ",
    # Common nouns (frequent but not meaningful)
    "කාරය", "කාරිය", "විට", "දවස", "වර්ෂය", "මාසය", "විදිය", "කරුණ", "විස්තර",
    # Time/place indicators
    "මෙහි", "එහි", "මෙතැන", "එතැන", "මෙම", "එම", "මේ", "ඒ", "අද", "ඊයේ", "හෙට",
    # Numbers (common)
    "එක", "දෙක", "තුන", "හතර", "පහ", "සය", "හත", "අට", "නවය", "දහය",
    # Common question words
    "කුමක්", "කවුද", "කොහේ", "කවදා", "කොහොම", "කොහොමද", "මන්ද", "කුමක්ද",
    # Common prepositions
    "ඇතුළත", "පිටත", "ඉහළ", "පහළ", "ඉදිරියෙන්", "පසුපසින්", "අසල", "අයිති",
    # English words commonly used in Sinhala news
    "sri", "lanka", "lk", "adaderana", "media", "news", "president", "minister",
    # Domain-specific frequent tokens to drop (Sinhala)
    "ප්", "තිබේ", "ඇති", "බව", "පවසයි", "වූ", "දිස්ත්", "හේතුවෙන්", "සඳහා",
    "විද්", "ගෙන", "මත්ද්", "රව්", "ශ්", "ක්", "රිකට්", "රී"
])

# Regex for Sinhala Unicode (U+0D80–U+0DFF) + English + numbers
_TOKEN_RE = re.compile(r"[\u0D80-\u0DFFa-zA-Z0-9]+", re.UNICODE)

def tokenize(text: str):
    # Don't lowercase Sinhala text - preserve Unicode characters
    tokens = _TOKEN_RE.findall(text)
    return [t for t in tokens if t not in SINHALA_STOPWORDS and len(t) > 1]

def _text_from_item(item: dict) -> str:
    return f"{item.get('title','')} {item.get('description','')}"

# -------------------------
# DB Loader - SinhalaNewsItem
# -------------------------
def load_news_from_db(since: datetime = None):
    if engine is None or SinhalaNewsItem is None:
        raise RuntimeError("Database engine or SinhalaNewsItem model not configured.")
    with Session(engine) as session:
        stmt = select(SinhalaNewsItem)
        if since:
            if hasattr(SinhalaNewsItem, "timestamp"):
                stmt = stmt.where(SinhalaNewsItem.timestamp >= since)
            elif hasattr(SinhalaNewsItem, "datetime"):
                stmt = stmt.where(SinhalaNewsItem.datetime >= since)
            else:
                since_date_str = since.date().isoformat()
                stmt = stmt.where(SinhalaNewsItem.date >= since_date_str)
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
        print(f"[Dashboard] exported Sinhala category dashboard to {DASHBOARD_JSON} at {now_iso()}")
    except Exception as e:
        print("[Dashboard] export failed:", e)
        traceback.print_exc()

# -------------------------
# Main pipeline
# -------------------------
def process_news(items: list):
    """
    Processes Sinhala news items, updates keyword scores and history, exports dashboard,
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
    print("[Startup] loading Sinhala news from last 24h")
    try:
        items = load_news_from_db(since=datetime.now(timezone.utc)-timedelta(hours=24))
        print(f"[Startup] loaded {len(items)} Sinhala items")
        results = process_news(items)
        print("[Startup] Processed Sinhala news. Summary:")
        print("Category scores:", results.get("category_scores", {}))
        print("Hot keywords per category:", results.get("hot_keywords_per_category", {}))
    except Exception as e:
        print("[Startup] failed:", e)
        traceback.print_exc()


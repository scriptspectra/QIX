# professional_news_trends_hotkeys.py
"""
Full professional news trends engine with:
- embeddings (sentence-transformers) + FAISS persistence
- HDBSCAN clustering
- transformer sentiment analysis
- anomaly detection (z-score)
- EMA-smoothed category scores + historical EMA
- live updating from DB (polling)
- trending per category (token counts)
- NEW: time-decayed hot-keyword scoring per category + historical series (ready-to-plot)
- dashboard JSON export every live cycle
"""

from typing import List, Dict, Any, Tuple
import numpy as np
from collections import Counter, deque, defaultdict
from datetime import datetime, timedelta
import pickle
import sqlite3
import threading
import time
import json
import os
import re
import math

# NLP & ML imports
from sentence_transformers import SentenceTransformer
import hdbscan
import faiss
from transformers import pipeline
from scipy.stats import zscore

# -------------------------
# CONFIGURATION
# -------------------------
EMBEDDING_MODEL_NAME = "all-MiniLM-L6-v2"
SENTIMENT_MODEL_NAME = "cardiffnlp/twitter-roberta-base-sentiment"

EMBEDDING_MODEL = SentenceTransformer(EMBEDDING_MODEL_NAME)
SENTIMENT_MODEL = pipeline("sentiment-analysis", model=SENTIMENT_MODEL_NAME)

# file/database settings
DB_FILE = "news.db"               # change to your DB connection if not sqlite
EMB_FILE = "news_embeddings.pkl"
FAISS_FILE = "faiss.index"
DASHBOARD_JSON = "dashboard.json"

# FAISS / embeddings runtime state
faiss_index = None
news_embeddings: List[np.ndarray] = []
news_items: List[Dict[str, Any]] = []
embedding_dim = EMBEDDING_MODEL.get_sentence_embedding_dimension()

# live update settings
LIVE_UPDATE_INTERVAL = 60 * 5  # 5 minutes
last_check = datetime.utcnow() - timedelta(minutes=5)

# EMA & rolling buffer for historical EMA plots
ALPHA = 0.4
BUFFER_MAX = 48  # number of historical slots to keep (e.g., 48 * 5min ~ 4 hours; adjust)
buffer: deque = deque(maxlen=BUFFER_MAX)
prev_scores: Dict[str, float] = {}
historical_ema: Dict[str, deque] = {}  # category -> deque of {"timestamp", "score"}

# Hot keywords time-decay config
HOT_HALF_LIFE_HOURS = 12.0  # half life of keyword score (in hours) -- recent mentions impact more
HOT_DECAY_LAMBDA = math.log(2) / (HOT_HALF_LIFE_HOURS * 3600.0)  # lambda for exp(-lambda * seconds)
HOT_TOP_N = 10  # top N keywords per category to include in dashboard
HOT_HISTORY_MAX = 96  # historical points per keyword (for plotting)

# internal storage for per-category keyword scores and history
# category -> {keyword: score}
category_keyword_scores: Dict[str, Dict[str, float]] = defaultdict(dict)
# category -> keyword -> deque of {"timestamp","score"}
category_keyword_history: Dict[str, Dict[str, deque]] = defaultdict(lambda: defaultdict(lambda: deque(maxlen=HOT_HISTORY_MAX)))

# tokenization/stopwords
STOPWORDS = set([
    "a","about","above","after","again","against","all","am","an","and","any","are","as","at","be",
    "because","been","before","being","below","between","both","but","by","can","cannot","could",
    "did","do","does","doing","down","during","each","few","for","from","further",
    "had","has","have","having","he","her","here","hers","him","his","how","i","if","in","into","is",
    "it","its","me","more","most","my","no","nor","not","of","off","on","once","only","or","other",
    "our","out","over","own","same","she","so","some","such","than","that","the","their","them",
    "then","there","these","they","this","those","to","too","under","until","up","very","was","we",
    "were","what","when","where","which","while","who","whom","why","with","would","you","your"
])
_TOKEN_RE = re.compile(r"[a-z0-9']{2,}", re.IGNORECASE)

# anomaly threshold z-score
ANOMALY_Z_THRESH = 2.0

# -------------------------
# UTILITY FUNCTIONS
# -------------------------
def now_iso() -> str:
    return datetime.utcnow().isoformat()

def _tokenize_text(text: str) -> List[str]:
    """Simple tokenizer that lowercases, extracts tokens and filters stopwords."""
    if not text:
        return []
    tokens = _TOKEN_RE.findall(text.lower())
    return [t for t in tokens if t not in STOPWORDS and len(t) > 2]

def _text_from_item(item: Dict[str, Any]) -> str:
    return f"{item.get('title','')} {item.get('description','')}"

# -------------------------
# DATABASE FUNCTIONS
# -------------------------
def load_news_from_db(since: datetime = None) -> List[Dict[str, Any]]:
    """Load news items from DB with optional time filter. Assumes SQLite table columns:
       title TEXT, description TEXT, source TEXT, category TEXT, timestamp TEXT (ISO).
    """
    conn = sqlite3.connect(DB_FILE)
    cur = conn.cursor()
    query = "SELECT title, description, source, category, timestamp FROM news"
    params = ()
    if since:
        query += " WHERE timestamp >= ?"
        params = (since.isoformat(),)
    cur.execute(query, params)
    rows = cur.fetchall()
    conn.close()
    return [
        {"title": r[0], "description": r[1], "source": r[2], "category": r[3] or "uncategorized", "timestamp": r[4]}
        for r in rows
    ]

# -------------------------
# EMBEDDINGS / FAISS PERSISTENCE
# -------------------------
def embed_news(items: List[Dict[str, Any]]) -> np.ndarray:
    texts = [ _text_from_item(it) for it in items ]
    return EMBEDDING_MODEL.encode(texts, convert_to_numpy=True, normalize_embeddings=True)

def load_embeddings():
    global news_embeddings, faiss_index
    if os.path.exists(EMB_FILE) and os.path.exists(FAISS_FILE):
        try:
            with open(EMB_FILE, "rb") as f:
                news_embeddings = pickle.load(f)
            faiss_index = faiss.read_index(FAISS_FILE)
            print("[Embeddings] Loaded embeddings and FAISS index from disk.")
        except Exception as e:
            print("[Embeddings] Failed to load embeddings from disk:", e)
            news_embeddings = []
            faiss_index = None
    else:
        news_embeddings = []
        faiss_index = None
        print("[Embeddings] No existing embeddings found. Starting fresh.")

def save_embeddings():
    try:
        with open(EMB_FILE, "wb") as f:
            pickle.dump(news_embeddings, f)
        if faiss_index is not None:
            faiss.write_index(faiss_index, FAISS_FILE)
    except Exception as e:
        print("[Embeddings] Save failed:", e)

def add_to_index(items: List[Dict[str, Any]]):
    """Embed items and add to FAISS + in-memory lists; persist to disk."""
    global faiss_index, news_embeddings, news_items
    if not items:
        return
    embs = embed_news(items)
    if faiss_index is None:
        # IndexFlatIP expects vectors normalized for cosine similarity
        faiss_index = faiss.IndexFlatIP(embedding_dim)
    faiss_index.add(embs.astype(np.float32))
    news_embeddings.extend(embs.tolist())
    news_items.extend(items)
    save_embeddings()

# -------------------------
# CLUSTERING, SENTIMENT, ANOMALY
# -------------------------
def cluster_news(embeddings: np.ndarray) -> np.ndarray:
    """HDBSCAN clustering on embeddings (euclidean metric)."""
    if embeddings is None or len(embeddings) == 0:
        return np.array([])
    clusterer = hdbscan.HDBSCAN(min_cluster_size=3, metric='euclidean')
    labels = clusterer.fit_predict(embeddings)
    return labels

def analyze_sentiment(items: List[Dict[str, Any]]) -> List[float]:
    texts = [ _text_from_item(it) for it in items ]
    if not texts:
        return []
    results = SENTIMENT_MODEL(texts, truncation=True)
    scores = []
    for r in results:
        label = r['label'].lower()
        if label in ("positive","pos"):
            scores.append(float(r["score"]))            # positive -> score
        elif label in ("negative","neg"):
            scores.append(float(1.0 - r["score"]))      # invert negative so larger always >0.5
        else:
            scores.append(0.5)
    return scores

def detect_anomalies(cluster_counts: Dict[int,int], z_thresh: float = ANOMALY_Z_THRESH) -> List[int]:
    counts = np.array(list(cluster_counts.values()), dtype=float)
    if counts.size == 0:
        return []
    if counts.size == 1:
        return []
    zs = zscore(counts)
    anomalies = []
    for (cluster_id, zval) in zip(cluster_counts.keys(), zs):
        if zval > z_thresh:
            anomalies.append(cluster_id)
    return anomalies

# -------------------------
# KEYWORD HOT-SCORING (TIME-DECAYED)
# -------------------------
def _decay_scores(scores: Dict[str, float], seconds_elapsed: float):
    """Apply exponential decay to all scores in-place."""
    if seconds_elapsed <= 0:
        return
    decay = math.exp(-HOT_DECAY_LAMBDA * seconds_elapsed)
    for k in list(scores.keys()):
        scores[k] *= decay
        # small threshold: drop extremely small scores to keep dict small
        if scores[k] < 1e-6:
            del scores[k]

def update_hot_keyword_scores(items: List[Dict[str, Any]]):
    """
    Update per-category keyword scores with decay:
    - decay existing scores based on time since last update
    - increment scores for keywords found in new items
    - update per-keyword history deques for plotting
    """
    now = datetime.utcnow()
    # We keep a global "last keyword update" timestamp stored per category for decay calculation
    if not hasattr(update_hot_keyword_scores, "last_update"):
        update_hot_keyword_scores.last_update = now

    elapsed = (now - update_hot_keyword_scores.last_update).total_seconds()
    # Decay all existing scores per category
    for cat, scores in category_keyword_scores.items():
        _decay_scores(scores, elapsed)

    # Process new items: weight each token by recency weight (here we use 1.0 per mention)
    for item in items:
        cat = item.get("category", "uncategorized")
        txt = _text_from_item(item).lower()
        tokens = _tokenize_text_simple(txt)
        # count occurrences per item to avoid giving more weight to repeated words in same item
        tok_counts = Counter(tokens)
        for tok, cnt in tok_counts.items():
            # additive weight: 1 * count (you can adjust weighting by source, word position, title>desc etc.)
            category_keyword_scores[cat][tok] = category_keyword_scores[cat].get(tok, 0.0) + float(cnt)

    # After updates, store snapshot into per-keyword history
    # For each category, compute top K and append their current scores to history
    for cat, scores in category_keyword_scores.items():
        # ensure history dict exists
        hist_map = category_keyword_history[cat]
        # For stability, take top M tokens by score
        top_tokens = sorted(scores.items(), key=lambda x: x[1], reverse=True)[:HOT_TOP_N]
        for tok, score in top_tokens:
            if tok not in hist_map:
                hist_map[tok] = deque(maxlen=HOT_HISTORY_MAX)
            hist_map[tok].append({
                "timestamp": now.isoformat(),
                "score": round(score, 6)
            })

    update_hot_keyword_scores.last_update = now

def _tokenize_text_simple(text: str) -> List[str]:
    """A simpler tokenization (lower + regex) for hotkey extraction, uses STOPWORDS."""
    toks = _TOKEN_RE.findall(text)
    return [t.lower() for t in toks if t.lower() not in STOPWORDS and len(t) > 2]

# -------------------------
# TRENDING PER CATEGORY (TF style) & COMPARE
# -------------------------
def trending_keywords_tf(items: List[Dict[str, Any]], top_n: int = 5) -> Dict[str, List[Tuple[str,int]]]:
    """Return top_n keywords per category by raw TF counts (for comparison/explainability)."""
    category_map: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for item in items:
        cat = item.get("category", "uncategorized")
        category_map[cat].append(item)
    result: Dict[str, List[Tuple[str,int]]] = {}
    for cat, cat_items in category_map.items():
        counter = Counter()
        for it in cat_items:
            tokens = _tokenize_text_simple(_text_from_item(it).lower())
            counter.update(tokens)
        result[cat] = counter.most_common(top_n)
    return result

def compare_trending(new: Dict[str, List[str]], old: Dict[str, List[str]]) -> Dict[str, List[str]]:
    diff = {}
    for cat, keywords in new.items():
        old_set = set(old.get(cat, []))
        diff[cat] = [k for k in keywords if k not in old_set]
    return diff

# -------------------------
# CATEGORY SCORES + EMA
# -------------------------
def compute_category_scores(items: List[Dict[str, Any]]) -> Dict[str, float]:
    counts = Counter(i.get("category", "uncategorized") for i in items)
    total = max(sum(counts.values()), 1)
    return {cat: min(100.0, (count / total) * 100.0) for cat, count in counts.items()}

def ema(prev: Dict[str, float], curr: Dict[str, float], alpha: float) -> Dict[str, float]:
    if not prev:
        return curr.copy()
    out = {}
    for k, v in curr.items():
        p = prev.get(k, v)
        out[k] = round(alpha * v + (1 - alpha) * p, 4)
    # ensure prev keys that disappeared don't vanish abruptly: keep them with decay (optional)
    for k in prev.keys():
        if k not in out:
            out[k] = round((1 - alpha) * prev[k], 4)
    return out

# -------------------------
# FULL BATCH PIPELINE
# -------------------------
def process_news(items: List[Dict[str, Any]]) -> Dict[str, Any]:
    """
    Full pipeline:
    - Add to FAISS/embeddings
    - Cluster all stored embeddings
    - Compute per-cluster keywords, sentiment, counts
    - Detect anomalies
    - Compute EMA-smoothed category scores + historical EMA
    - Update hot-keyword time-decayed scores + history
    - Return a dictionary with all outputs
    """
    global prev_scores, buffer, historical_ema

    if not items:
        return {}

    # 1) add to index and build embeddings
    add_to_index(items)

    # prepare numpy embeddings for clustering
    if len(news_embeddings) == 0:
        return {}
    embeddings = np.array(news_embeddings, dtype=np.float32)

    # 2) clustering
    labels = cluster_news(embeddings)

    # 3) collect clusters
    cluster_map: Dict[int, List[Dict[str, Any]]] = {}
    for idx, label in enumerate(labels):
        if label == -1:
            continue
        cluster_map.setdefault(int(label), []).append(news_items[idx])

    # 4) per-cluster keywords and sentiment and counts
    cluster_keywords: Dict[int, List[str]] = {}
    cluster_sentiments: Dict[int, float] = {}
    cluster_counts: Dict[int, int] = {}
    for label, items_in_cluster in cluster_map.items():
        combined = " ".join(_text_from_item(it) for it in items_in_cluster).lower()
        toklist = _tokenize_text_simple(combined)
        counter = Counter(toklist)
        cluster_keywords[label] = [w for w, _ in counter.most_common(7)]
        sents = analyze_sentiment(items_in_cluster)
        cluster_sentiments[label] = float(np.mean(sents)) if sents else 0.5
        cluster_counts[label] = len(items_in_cluster)

    # 5) anomalies
    anomalies = detect_anomalies(cluster_counts)

    # 6) category scores and EMA smoothing + historical EMA storage
    raw_scores = compute_category_scores(items)
    smoothed = ema(prev_scores, raw_scores, ALPHA)
    prev_scores = smoothed

    # update historical ema per category
    ts = now_iso()
    for cat, score in smoothed.items():
        if cat not in historical_ema:
            historical_ema[cat] = deque(maxlen=BUFFER_MAX)
        historical_ema[cat].append({"timestamp": ts, "score": score})

    # 7) trending per category by TF (explainability)
    trending_tf = trending_keywords_tf(items, top_n=HOT_TOP_N)

    # 8) hot keyword time-decay update & history
    update_hot_keyword_scores(items)

    # 9) prepare top-N hot keywords per category from the decayed scores
    hot_keywords_per_category: Dict[str, List[Tuple[str, float]]] = {}
    for cat, scores in category_keyword_scores.items():
        top = sorted(scores.items(), key=lambda x: x[1], reverse=True)[:HOT_TOP_N]
        hot_keywords_per_category[cat] = [(tok, round(score, 6)) for tok, score in top]

    # 10) prepare historical series for hot keywords (only include top tokens)
    hot_history_for_dashboard: Dict[str, Dict[str, List[Dict[str, Any]]]] = {}
    for cat, hist_map in category_keyword_history.items():
        hot_history_for_dashboard[cat] = {}
        # include only the tokens currently in top list (to limit payload)
        top_tokens = [t for t, _ in hot_keywords_per_category.get(cat, [])]
        for tok in top_tokens:
            hot_history_for_dashboard[cat][tok] = list(hist_map.get(tok, []))

    # 11) final payload
    payload = {
        "timestamp": ts,
        "clusters": cluster_map,
        "cluster_keywords": cluster_keywords,
        "cluster_sentiments": cluster_sentiments,
        "cluster_counts": cluster_counts,
        "anomalies": anomalies,
        "category_scores": smoothed,
        "trending_tf_per_category": {k: [w for w, _ in v] for k, v in trending_tf.items()},
        "hot_keywords_per_category": hot_keywords_per_category,
        "hot_keyword_history": hot_history_for_dashboard,
        "historical_ema": {cat: list(hist) for cat, hist in historical_ema.items()}
    }
    return payload

# -------------------------
# DASHBOARD EXPORT
# -------------------------
def export_dashboard_json(results: Dict[str, Any]):
    """Write the results to the dashboard JSON file in a frontend friendly format."""
    try:
        with open(DASHBOARD_JSON, "w", encoding="utf-8") as f:
            json.dump(results, f, ensure_ascii=False, indent=2)
        print(f"[Dashboard] exported to {DASHBOARD_JSON} at {now_iso()}")
    except Exception as e:
        print("[Dashboard] export failed:", e)

# -------------------------
# LIVE UPDATER
# -------------------------
def live_update_loop():
    """Poll DB for new items and process them."""
    global last_check
    print("[Live] starting live update loop, polling every", LIVE_UPDATE_INTERVAL, "seconds")
    while True:
        now = datetime.utcnow()
        try:
            new_news = load_news_from_db(since=last_check)
            if new_news:
                print(f"[Live] {len(new_news)} new items found since {last_check.isoformat()}. Processing...")
                results = process_news(new_news)
                export_dashboard_json(results)
            else:
                # still run decay-only step (decay scores even if no new items)
                # we call update_hot_keyword_scores with empty list to force decay
                update_hot_keyword_scores([])
            last_check = now
        except Exception as e:
            print("[Live] error during live_update_loop:", e)
        time.sleep(LIVE_UPDATE_INTERVAL)

def start_live_updates():
    t = threading.Thread(target=live_update_loop, daemon=True)
    t.start()
    print("[Live] live update thread started (daemon).")

# -------------------------
# UTILITY: quick CLI runner
# -------------------------
if __name__ == "__main__":
    print("[Startup] Loading embeddings and starting system...")
    load_embeddings()

    # initial run: load last 24 hours and last week and process both (so dashboard has context)
    now = datetime.utcnow()
    news_24h = load_news_from_db(since=now - timedelta(hours=24))
    news_week = load_news_from_db(since=now - timedelta(days=7))

    if news_week:
        print(f"[Startup] Processing {len(news_week)} items from last week for baseline.")
        baseline = process_news(news_week)
        export_dashboard_json(baseline)
    if news_24h:
        print(f"[Startup] Processing {len(news_24h)} items from last 24h.")
        results_24h = process_news(news_24h)
        export_dashboard_json(results_24h)

    # Start live thread
    start_live_updates()

    # Keep main thread alive (if run as script)
    try:
        while True:
            time.sleep(60)
    except KeyboardInterrupt:
        print("[Shutdown] Interrupted by user. Exiting.")

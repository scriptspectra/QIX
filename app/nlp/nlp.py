# professional_news_trends_hotkeys_fixed.py
"""
Full professional news trends engine (Postgres/SQLModel-compatible).

Fixed & improved:
 - thread-safety with state_lock
 - consistent embeddings type (list[np.ndarray]) and stacked saving
 - atomic save/load for embeddings & FAISS with dimension validation
 - fallback embedding (TF-IDF) if sentence_transformers missing
 - robust sentiment mapping with graceful fallback
 - safer DB loader and timestamp handling
 - batching + optimized add_to_index
 - trim_memory rebuilds FAISS correctly
 - helpful utilities: rebuild_index_from_items, reindex_from_db
"""

from typing import List, Dict, Any, Tuple
import numpy as np
from collections import Counter, deque, defaultdict
from datetime import datetime, timedelta
import pickle
import threading
import time
import json
import os
import re
import math
import tempfile
import traceback

# SQLModel / Postgres
from sqlmodel import Session, select

# Import your existing SQLModel models & engine (adjust path if different)
# from app.db import NewsItem, engine
# For this file to run, ensure app.db.NewsItem and engine are importable.
try:
    from app.db import NewsItem, engine
except Exception as e:
    # Keep imports lazy/fail-safe. If you test standalone, provide your own DB objects.
    NewsItem = None
    engine = None
    print("[Init] Warning: app.db.NewsItem or engine not found. DB functions will fail until configured.")
    # You might want to raise here in production, but keep it permissive for testing.

# -------------------------
# Attempt to import optional heavy libs, provide fallbacks
# -------------------------
USE_SENTENCE_TRANSFORMERS = False
USE_TRANSFORMERS_SENTIMENT = False
SENTENCE_TRANSFORMER_NAME = "all-MiniLM-L6-v2"
SENTIMENT_MODEL_NAME = "cardiffnlp/twitter-roberta-base-sentiment"

# fallback TF-IDF embedding components
TFIDF_FALLBACK = True
_tfidf_vectorizer = None

try:
    from sentence_transformers import SentenceTransformer
    USE_SENTENCE_TRANSFORMERS = True
except Exception as e:
    USE_SENTENCE_TRANSFORMERS = False
    print("[Init] sentence_transformers not available. Falling back to TF-IDF embeddings. Install with: pip install sentence-transformers")
    # We'll lazily build a TF-IDF vectorizer on first use as fallback.
    try:
        from sklearn.feature_extraction.text import TfidfVectorizer
    except Exception as ex:
        TfidfVectorizer = None
        TFIDF_FALLBACK = False
        print("[Init] sklearn not available for TF-IDF fallback. Install scikit-learn or install sentence-transformers.")

try:
    from transformers import pipeline
    USE_TRANSFORMERS_SENTIMENT = True
except Exception:
    USE_TRANSFORMERS_SENTIMENT = False
    print("[Init] transformers not available for sentiment pipeline. Sentiment will fallback to neutral scores.")

# hdbscan is optional (you used it earlier). If missing, fall back to a naive clustering.
try:
    import hdbscan
    USE_HDBSCAN = True
except Exception:
    USE_HDBSCAN = False
    print("[Init] hdbscan not available; falling back to simple heuristic clustering. Install with: pip install hdbscan")

# faiss - vector index. If missing, we must fail over to using brute-force numpy search (slower).
try:
    import faiss
    USE_FAISS = True
except Exception:
    USE_FAISS = False
    faiss = None
    print("[Init] faiss not available; similarity search will fall back to numpy (slower). Install with: pip install faiss-cpu or faiss-gpu")

# sentiment pipeline initialization (maybe None)
SENTIMENT_PIPELINE = None
if USE_TRANSFORMERS_SENTIMENT:
    try:
        SENTIMENT_PIPELINE = pipeline("sentiment-analysis", model=SENTIMENT_MODEL_NAME, truncation=True)
    except Exception as e:
        # Could be model missing locally; try generic pipeline
        try:
            SENTIMENT_PIPELINE = pipeline("sentiment-analysis")
        except Exception:
            SENTIMENT_PIPELINE = None
            print("[Init] Failed to initialize sentiment pipeline; will fallback to neutral scores.")
else:
    SENTIMENT_PIPELINE = None

# Embedding model handle
EMBEDDING_MODEL = None
if USE_SENTENCE_TRANSFORMERS:
    try:
        # try to prefer GPU if available via env or default
        # DO NOT crash if model fails to load; use TF-IDF fallback.
        EMBEDDING_MODEL = SentenceTransformer(SENTENCE_TRANSFORMER_NAME)
    except Exception as e:
        print("[Init] Failed to load SentenceTransformer model:", e)
        EMBEDDING_MODEL = None

# -------------------------
# CONFIGURATION
# -------------------------
EMB_FILE = "news_embeddings.npy.pkl"  # stored as stacked ndarray pickled
FAISS_FILE = "faiss.index"
DASHBOARD_JSON = "dashboard.json"

# FAISS / embeddings runtime state
faiss_index = None
# keep list of 1D np.ndarray float32 per-row for easy append/pop
news_embeddings: List[np.ndarray] = []
news_items: List[Dict[str, Any]] = []
embedding_dim = EMBEDDING_MODEL.get_sentence_embedding_dimension() if EMBEDDING_MODEL is not None else None

# thread safety
state_lock = threading.RLock()

# live update settings
LIVE_UPDATE_INTERVAL = 60 * 5  # 5 minutes
last_check = datetime.utcnow() - timedelta(minutes=5)

# EMA & rolling buffer for historical EMA plots
ALPHA = 0.4
BUFFER_MAX = 48
buffer: deque = deque(maxlen=BUFFER_MAX)
prev_scores: Dict[str, float] = {}
historical_ema: Dict[str, deque] = {}

# Hot keywords time-decay config
HOT_HALF_LIFE_HOURS = 12.0
HOT_DECAY_LAMBDA = math.log(2) / (HOT_HALF_LIFE_HOURS * 3600.0)
HOT_TOP_N = 10
HOT_HISTORY_MAX = 96

# internal storage for per-category keyword scores and history
category_keyword_scores: Dict[str, Dict[str, float]] = defaultdict(dict)
category_keyword_history: Dict[str, Dict[str, deque]] = defaultdict(lambda: defaultdict(lambda: deque(maxlen=HOT_HISTORY_MAX)))

# -------------------------
# TOKENIZATION + STOPWORDS CACHING
# -------------------------

from functools import lru_cache
import nltk
from nltk.corpus import stopwords

# ---- STOPWORDS CACHE ----
@lru_cache(maxsize=1)
def get_english_stopwords():
    try:
        stopwords.words("english")
    except LookupError:
        nltk.download("stopwords")
        nltk.download("punkt")
    return set(stopwords.words("english"))

EN_STOPWORDS = get_english_stopwords()

# Merge your custom list + NLTK stopwords only once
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
    "which","while","who","whom","why","with","would","you","your","sri","lanka",
    "media","president","minister","monday","tuesday","wednesday","thursday",
    "friday","saturday","sunday","has","will","its","been","said","million","meta",
    "new","one","first","adaderana","hot","lk","due","reddit","people","country",
    "ft","dailymirror","newswire","newsfirst","us","general", "said", "like",
]) | EN_STOPWORDS

# ---- TOKENIZER CACHE ----
@lru_cache(maxsize=50000)  # caching last 50k tokenizations
def cached_tokenize(text: str):
    if not text:
        return []
    tokens = _TOKEN_RE.findall(text.lower())
    return tuple(t for t in tokens if t not in STOPWORDS and len(t) > 2)

_TOKEN_RE = re.compile(r"[a-z0-9']{2,}", re.IGNORECASE)

# anomaly threshold z-score
ANOMALY_Z_THRESH = 2.0

# -------------------------
# MEMORY MANAGEMENT
# -------------------------
MAX_MEMORY_ITEMS = 10000  # keep only last N items in memory

def now_iso() -> str:
    return datetime.utcnow().isoformat()

def _tokenize_text(text: str) -> List[str]:
    return list(cached_tokenize(text.lower()))

def _tokenize_text_simple(text: str) -> List[str]:
    return list(cached_tokenize(text.lower()))

def _text_from_item(item: Dict[str, Any]) -> str:
    return f"{item.get('title','')} {item.get('description','')}"

# -------------------------
# DATABASE (Postgres via SQLModel)
# -------------------------
def load_news_from_db(since: datetime = None) -> List[Dict[str, Any]]:
    if engine is None or NewsItem is None:
        raise RuntimeError("Database engine or NewsItem model not configured (app.db).")
    with Session(engine) as session:
        statement = select(NewsItem)
        if since:
            # Prefer proper datetime field if available
            try:
                if hasattr(NewsItem, "timestamp"):
                    statement = select(NewsItem).where(NewsItem.timestamp >= since)
                elif hasattr(NewsItem, "datetime"):
                    statement = select(NewsItem).where(NewsItem.datetime >= since)
                else:
                    since_date_str = since.date().isoformat()
                    # fallback (string comparison)
                    statement = select(NewsItem).where(NewsItem.date >= since_date_str)
            except Exception:
                since_date_str = since.date().isoformat()
                statement = select(NewsItem).where(NewsItem.date >= since_date_str)
        rows = session.exec(statement).all()

    items = []
    for row in rows:
        try:
            if getattr(row, "datetime", None):
                ts = row.datetime.isoformat()
            elif getattr(row, "timestamp", None):
                ts = row.timestamp.isoformat()
            else:
                ts = f"{getattr(row,'date','') }T{getattr(row,'time','')}"
        except Exception:
            ts = now_iso()
        items.append({
            "title": getattr(row, "title", "") or "",
            "description": getattr(row, "description", "") or "",
            "source": getattr(row, "source", "") or "",
            "category": getattr(row, "category", None) or "uncategorized",
            "timestamp": ts
        })
    return items

# -------------------------
# EMBEDDINGS / FAISS PERSISTENCE
# -------------------------
def _stack_embeddings() -> np.ndarray:
    """Return stacked ndarray (N, D) from news_embeddings list; empty array if none."""
    if not news_embeddings:
        return np.empty((0, embedding_dim if embedding_dim is not None else 0), dtype=np.float32)
    return np.vstack([e.astype(np.float32) for e in news_embeddings])

def save_embeddings():
    """Atomically save embeddings (stacked numpy) and FAISS index to disk."""
    global news_embeddings, faiss_index, embedding_dim
    try:
        with state_lock:
            stacked = _stack_embeddings()
        # atomic write for pickle
        fd, tmpname = tempfile.mkstemp(prefix="embtmp_", suffix=".pkl")
        os.close(fd)
        try:
            with open(tmpname, "wb") as f:
                pickle.dump(stacked, f, protocol=pickle.HIGHEST_PROTOCOL)
            os.replace(tmpname, EMB_FILE)
        finally:
            if os.path.exists(tmpname):
                try:
                    os.remove(tmpname)
                except Exception:
                    pass

        if USE_FAISS and faiss_index is not None:
            tmp_idx = FAISS_FILE + ".tmp"
            faiss.write_index(faiss_index, tmp_idx)
            os.replace(tmp_idx, FAISS_FILE)
        print("[Embeddings] Saved embeddings and FAISS index.")
    except Exception as e:
        print("[Embeddings] Save failed:", e)
        traceback.print_exc()

def load_embeddings():
    """Load embeddings and FAISS index from disk, validating dimension. If incompatible, start fresh."""
    global news_embeddings, faiss_index, embedding_dim
    with state_lock:
        if os.path.exists(EMB_FILE):
            try:
                with open(EMB_FILE, "rb") as f:
                    stacked = pickle.load(f)
                if stacked is None or len(stacked.shape) != 2:
                    raise ValueError("Bad embeddings on disk")
                if embedding_dim is None:
                    # If we don't have an embedding_dim (no sentence-transformers), set it from file
                    embedding_dim = int(stacked.shape[1])
                if stacked.shape[1] != embedding_dim:
                    print(f"[Embeddings] Dimension mismatch: file {stacked.shape[1]} vs expected {embedding_dim}. Recomputing.")
                    news_embeddings = []
                    faiss_index = None
                    return
                news_embeddings = [stacked[i].astype(np.float32) for i in range(stacked.shape[0])]
                if USE_FAISS and os.path.exists(FAISS_FILE):
                    try:
                        faiss_index = faiss.read_index(FAISS_FILE)
                        # ensure index dimension matches
                        idx_d = faiss_index.d if hasattr(faiss_index, "d") else None
                        if idx_d is not None and idx_d != embedding_dim:
                            print(f"[Embeddings] FAISS index dim mismatch ({idx_d} != {embedding_dim}); rebuilding index.")
                            if news_embeddings:
                                faiss_index = faiss.IndexFlatIP(embedding_dim)
                                faiss_index.add(_stack_embeddings())
                            else:
                                faiss_index = None
                    except Exception as e:
                        print("[Embeddings] Failed to read FAISS index, attempting rebuild:", e)
                        traceback.print_exc()
                        if news_embeddings:
                            if USE_FAISS:
                                faiss_index = faiss.IndexFlatIP(embedding_dim)
                                faiss_index.add(_stack_embeddings())
                            else:
                                faiss_index = None
                else:
                    # No FAISS file; build from embeddings if possible
                    if news_embeddings and USE_FAISS:
                        faiss_index = faiss.IndexFlatIP(embedding_dim)
                        faiss_index.add(_stack_embeddings())
                    else:
                        faiss_index = None
                print("[Embeddings] Loaded embeddings and FAISS index from disk.")
                return
            except Exception as e:
                print("[Embeddings] Failed to load embeddings from disk:", e)
                traceback.print_exc()
        # fallback: start fresh
        news_embeddings = []
        faiss_index = None
        print("[Embeddings] No usable embeddings found. Starting fresh.")

def _ensure_embedding_dim(d: int):
    global embedding_dim
    if embedding_dim is None:
        embedding_dim = d

def embed_with_sentence_transformer(texts: List[str]) -> np.ndarray:
    global EMBEDDING_MODEL, embedding_dim
    if EMBEDDING_MODEL is None:
        # lazy load attempt
        try:
            EMBEDDING_MODEL = SentenceTransformer(SENTENCE_TRANSFORMER_NAME)
        except Exception:
            EMBEDDING_MODEL = None
    if EMBEDDING_MODEL is None:
        raise RuntimeError("SentenceTransformer is not available")
    embs = EMBEDDING_MODEL.encode(texts, convert_to_numpy=True, normalize_embeddings=True)
    _ensure_embedding_dim(embs.shape[1])
    return np.asarray(embs, dtype=np.float32)

def embed_with_tfidf(texts: List[str]) -> np.ndarray:
    global _tfidf_vectorizer, embedding_dim
    if TfidfVectorizer is None:
        raise RuntimeError("scikit-learn is required for TF-IDF fallback embeddings")
    if _tfidf_vectorizer is None:
        # fit on the provided texts (works as a local fallback). For best results, build
        # a corpus from your historical DB and persist the vectorizer.
        _tfidf_vectorizer = TfidfVectorizer(max_features=512, stop_words='english')
        _tfidf_vectorizer.fit(texts)
    vecs = _tfidf_vectorizer.transform(texts).toarray().astype(np.float32)
    # normalize rows for cosine via L2
    norms = np.linalg.norm(vecs, axis=1, keepdims=True)
    norms[norms == 0] = 1.0
    vecs = vecs / norms
    _ensure_embedding_dim(vecs.shape[1])
    return vecs

def embed_news(items: List[Dict[str, Any]]) -> np.ndarray:
    texts = [_text_from_item(it) for it in items]
    if USE_SENTENCE_TRANSFORMERS and EMBEDDING_MODEL is not None:
        try:
            return embed_with_sentence_transformer(texts)
        except Exception as e:
            print("[Embed] SentenceTransformer encoding failed, falling back to TF-IDF:", e)
    if TFIDF_FALLBACK and TfidfVectorizer is not None:
        try:
            return embed_with_tfidf(texts)
        except Exception as e:
            print("[Embed] TF-IDF fallback failed:", e)
    # last resort: character n-gram hashing (very cheap)
    vecs = []
    for t in texts:
        v = np.zeros(128, dtype=np.float32)
        for ch in t.lower():
            v[ord(ch) % 128] += 1.0
        n = np.linalg.norm(v)
        if n > 0:
            v = v / n
        vecs.append(v)
    _ensure_embedding_dim(128)
    return np.vstack(vecs)

def add_to_index(items: List[Dict[str, Any]]):
    global faiss_index, news_embeddings, news_items, embedding_dim
    if not items:
        return
    try:
        embs = embed_news(items)
    except Exception as e:
        print("[add_to_index] Embedding failed:", e)
        traceback.print_exc()
        return
    with state_lock:
        if USE_FAISS:
            if faiss_index is None:
                faiss_index = faiss.IndexFlatIP(embedding_dim)
            faiss_index.add(np.asarray(embs, dtype=np.float32))
        # append per-row 1D arrays for consistency
        for i in range(embs.shape[0]):
            news_embeddings.append(embs[i].astype(np.float32))
        news_items.extend(items)
        trim_memory()
        # persist
        save_embeddings()

# -------------------------
# CLUSTERING, SENTIMENT, ANOMALY
# -------------------------
def cluster_news(embeddings: np.ndarray) -> np.ndarray:
    if embeddings is None or len(embeddings) == 0:
        return np.array([])
    if USE_HDBSCAN:
        try:
            clusterer = hdbscan.HDBSCAN(min_cluster_size=3, metric='euclidean')
            labels = clusterer.fit_predict(embeddings)
            return labels
        except Exception as e:
            print("[Cluster] HDBSCAN failed:", e)
            traceback.print_exc()
    # fallback simple agglomerative by cosine similarity threshold greedy grouping
    n = embeddings.shape[0]
    labels = -1 * np.ones(n, dtype=int)
    label_idx = 0
    # Normalize if not already
    norms = np.linalg.norm(embeddings, axis=1, keepdims=True)
    norms[norms == 0] = 1.0
    embs_norm = embeddings / norms
    sim = embs_norm @ embs_norm.T
    TH = 0.6
    for i in range(n):
        if labels[i] != -1:
            continue
        # form group for i
        members = np.where(sim[i] >= TH)[0]
        if len(members) <= 1:
            labels[i] = -1
            continue
        for m in members:
            labels[m] = label_idx
        label_idx += 1
    return labels

def analyze_sentiment(items: List[Dict[str, Any]]) -> List[float]:
    texts = [_text_from_item(it) for it in items]
    if not texts:
        return []
    if SENTIMENT_PIPELINE is not None:
        try:
            results = SENTIMENT_PIPELINE(texts, truncation=True)
            scores = []
            for r in results:
                label = r.get("label", "")
                score = float(r.get("score", 0.5))
                l = label.lower()
                # Common mapping heuristics
                if l in ("positive", "pos") or "positive" in l or l == "label_2":
                    scores.append(score)
                elif l in ("negative", "neg") or "negative" in l or l == "label_0":
                    scores.append(1.0 - score)
                elif l in ("neutral",) or "neutral" in l or l == "label_1":
                    scores.append(0.5)
                else:
                    scores.append(0.5)
            return scores
        except Exception as e:
            print("[Sentiment] pipeline call failed, falling back to neutral:", e)
            traceback.print_exc()
    # fallback: keyword-based very naive sentiment
    out = []
    pos_kw = {"good","happy","positive","gain","rise","up","improve","benefit","win","success"}
    neg_kw = {"bad","loss","negative","drop","down","fall","decline","crisis","fail","attack"}
    for t in texts:
        l = t.lower()
        s = 0.5
        p = sum(1 for k in pos_kw if k in l)
        n = sum(1 for k in neg_kw if k in l)
        if p > n:
            s = min(1.0, 0.6 + 0.1 * (p - n))
        elif n > p:
            s = max(0.0, 0.4 - 0.1 * (n - p))
        out.append(s)
    return out

from scipy.stats import zscore

def detect_anomalies(cluster_counts: Dict[int,int], z_thresh: float = ANOMALY_Z_THRESH) -> List[int]:
    counts = np.array(list(cluster_counts.values()), dtype=float)
    if counts.size < 2:
        return []
    zs = zscore(counts)
    anomalies = []
    for (cluster_id, zval) in zip(cluster_counts.keys(), zs):
        if zval > z_thresh:
            anomalies.append(cluster_id)
    return anomalies

# -------------------------
# CLUSTER NAME MAPPING (AUTOMATIC)
# -------------------------
def generate_cluster_names_from_keywords(cluster_keywords: Dict[int, List[str]]) -> Dict[int, str]:
    names = {}
    for cid, keywords in cluster_keywords.items():
        if keywords:
            name = " / ".join(keywords[:3]).title()
        else:
            name = f"Cluster {cid}"
        names[cid] = name
    return names

def generate_cluster_names(cluster_map: Dict[int, List[Dict[str, Any]]]) -> Dict[int, str]:
    cluster_names = {}
    for cluster_id, items in cluster_map.items():
        combined = " ".join(_text_from_item(it) for it in items).lower()
        tokens = _tokenize_text_simple(combined)
        top_tokens = [w for w, _ in Counter(tokens).most_common(3)]
        name = " / ".join(top_tokens) if top_tokens else f"Cluster {cluster_id}"
        cluster_names[cluster_id] = name
    return cluster_names

# -------------------------
# KEYWORD HOT-SCORING (TIME-DECAYED)
# -------------------------
def _decay_scores(scores: Dict[str, float], seconds_elapsed: float):
    if seconds_elapsed <= 0:
        return
    decay = math.exp(-HOT_DECAY_LAMBDA * seconds_elapsed)
    for k in list(scores.keys()):
        scores[k] *= decay
        if scores[k] < 1e-6:
            del scores[k]

def update_hot_keyword_scores(items: List[Dict[str, Any]], cluster_labels: List[int] = None):
    now = datetime.utcnow()
    if not hasattr(update_hot_keyword_scores, "last_update"):
        update_hot_keyword_scores.last_update = now
    elapsed = (now - update_hot_keyword_scores.last_update).total_seconds()
    
    # decay all categories
    for cat, scores in category_keyword_scores.items():
        _decay_scores(scores, elapsed)
    
    for idx, item in enumerate(items):
        cat = f"cluster_{cluster_labels[idx]}" if cluster_labels is not None else "uncategorized"
        txt = _text_from_item(item).lower()
        tokens = _tokenize_text_simple(txt)
        tok_counts = Counter(tokens)
        for tok, cnt in tok_counts.items():
            category_keyword_scores[cat][tok] = category_keyword_scores[cat].get(tok, 0.0) + float(cnt)
    
    # update history for top tokens
    for cat, scores in category_keyword_scores.items():
        hist_map = category_keyword_history[cat]
        top_tokens = sorted(scores.items(), key=lambda x: x[1], reverse=True)[:HOT_TOP_N]
        for tok, score in top_tokens:
            if tok not in hist_map:
                hist_map[tok] = deque(maxlen=HOT_HISTORY_MAX)
            hist_map[tok].append({"timestamp": now.isoformat(), "score": round(score, 6)})
    
    update_hot_keyword_scores.last_update = now

# -------------------------
# TRENDING PER CATEGORY (TF style) & COMPARE
# -------------------------
def trending_keywords_tf(items: List[Dict[str, Any]], top_n: int = 5) -> Dict[str, List[Tuple[str,int]]]:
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
    for k in prev.keys():
        if k not in out:
            out[k] = round((1 - alpha) * prev[k], 4)
    return out

# -------------------------
# FULL BATCH PIPELINE
# -------------------------
# -------------------------
# FULL BATCH PIPELINE (CLUSTER-BASED)
# -------------------------
def process_news(items: List[Dict[str, Any]]) -> Dict[str, Any]:
    """
    Main processing pipeline. Accepts a list of news items (title, description, timestamp).
    Categorization, hot keywords, EMA, and trending are all based on clusters.
    """
    global prev_scores, buffer, historical_ema
    if not items:
        return {}

    # Add to index (embeds and persists)
    add_to_index(items)
    if len(news_embeddings) == 0:
        return {}

    # Cluster embeddings
    embeddings = _stack_embeddings()
    labels = cluster_news(embeddings)
    cluster_map: Dict[int, List[Dict[str, Any]]] = {}
    for idx, label in enumerate(labels):
        if label == -1:
            continue
        cluster_map.setdefault(int(label), []).append(news_items[idx])

    # Compute cluster keywords, sentiments, counts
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

    cluster_names_from_keywords = generate_cluster_names_from_keywords(cluster_keywords)
    anomalies = detect_anomalies(cluster_counts)

    # Category scores and EMA (now cluster-based)
    raw_scores = {f"cluster_{cid}": count for cid, count in cluster_counts.items()}
    smoothed = ema(prev_scores, raw_scores, ALPHA)
    prev_scores = smoothed
    ts = now_iso()
    for cat, score in smoothed.items():
        if cat not in historical_ema:
            historical_ema[cat] = deque(maxlen=BUFFER_MAX)
        historical_ema[cat].append({"timestamp": ts, "score": score})

    # Trending TF per cluster
    trending_tf: Dict[str, List[Tuple[str,int]]] = defaultdict(list)
    for idx, item in enumerate(items):
        cat = f"cluster_{labels[idx]}" if labels[idx] != -1 else "uncategorized"
        tokens = _tokenize_text_simple(_text_from_item(item).lower())
        counter = Counter(tokens)
        trending_tf[cat].extend(counter.items())
    # keep top N
    for cat in trending_tf:
        counter = Counter(dict(trending_tf[cat]))
        trending_tf[cat] = counter.most_common(HOT_TOP_N)

    # Hot keyword scoring per cluster
    update_hot_keyword_scores(items, cluster_labels=labels)
    hot_keywords_per_category: Dict[str, List[Tuple[str, float]]] = {}
    for cat, scores in category_keyword_scores.items():
        top = sorted(scores.items(), key=lambda x: x[1], reverse=True)[:HOT_TOP_N]
        hot_keywords_per_category[cat] = [(tok, round(score, 6)) for tok, score in top]

    # Hot history for dashboard
    hot_history_for_dashboard: Dict[str, Dict[str, List[Dict[str, Any]]]] = {}
    for cat, hist_map in category_keyword_history.items():
        hot_history_for_dashboard[cat] = {}
        top_tokens = [t for t, _ in hot_keywords_per_category.get(cat, [])]
        for tok in top_tokens:
            hot_history_for_dashboard[cat][tok] = list(hist_map.get(tok, []))

    payload = {
        "timestamp": ts,
        "clusters": cluster_map,
        "cluster_names": cluster_names_from_keywords,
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

    print("[Process] clusters:", cluster_names_from_keywords)
    return payload


# -------------------------
# DASHBOARD EXPORT
# -------------------------
def export_dashboard_json(results: Dict[str, Any]):
    try:
        with open(DASHBOARD_JSON, "w", encoding="utf-8") as f:
            json.dump(results, f, ensure_ascii=False, indent=2)
        print(f"[Dashboard] exported to {DASHBOARD_JSON} at {now_iso()}")
    except Exception as e:
        print("[Dashboard] export failed:", e)
        traceback.print_exc()

# -------------------------
# LIVE UPDATER
# -------------------------
def live_update_loop():
    global last_check
    print("[Live] starting live update loop, polling every", LIVE_UPDATE_INTERVAL, "seconds")
    while True:
        now = datetime.utcnow()
        try:
            new_news = []
            try:
                new_news = load_news_from_db(since=last_check)
            except Exception as e:
                print("[Live] load_news_from_db failed:", e)
                # continue; update hot-keys decay nonetheless
            if new_news:
                print(f"[Live] {len(new_news)} new items found since {last_check.isoformat()}. Processing...")
                results = process_news(new_news)
                export_dashboard_json(results)
            else:
                # Even if no new news, decay hot keyword scores
                update_hot_keyword_scores([])
            last_check = now
        except Exception as e:
            print("[Live] error during live_update_loop:", e)
            traceback.print_exc()
        time.sleep(LIVE_UPDATE_INTERVAL)

def start_live_updates():
    t = threading.Thread(target=live_update_loop, daemon=True)
    t.start()
    print("[Live] live update thread started (daemon).")

# -------------------------
# QUICK CLI RUNNER / UTILITIES
# -------------------------
def trim_memory():
    global news_embeddings, news_items, faiss_index, embedding_dim
    with state_lock:
        if len(news_items) > MAX_MEMORY_ITEMS:
            news_items = news_items[-MAX_MEMORY_ITEMS:]
            news_embeddings = news_embeddings[-MAX_MEMORY_ITEMS:]
            # rebuild faiss index from remaining embeddings
            if news_embeddings and USE_FAISS:
                stacked = _stack_embeddings()
                faiss_index = faiss.IndexFlatIP(embedding_dim)
                faiss_index.add(stacked)
            else:
                faiss_index = None
            save_embeddings()

def rebuild_index_from_items(items: List[Dict[str, Any]]):
    """Recompute embeddings for provided items and rebuild FAISS index from scratch."""
    global news_embeddings, news_items, faiss_index, embedding_dim
    if not items:
        return
    embs = embed_news(items)
    embs = np.asarray(embs, dtype=np.float32)
    with state_lock:
        if USE_FAISS:
            faiss_index = faiss.IndexFlatIP(embs.shape[1])
            faiss_index.add(embs)
        news_embeddings = [embs[i] for i in range(embs.shape[0])]
        news_items = items.copy()
        embedding_dim = embs.shape[1]
        save_embeddings()
    print("[Embeddings] Rebuilt index from items.")

def reindex_from_db(days_back: int = 7):
    """Convenience: load news from DB for last `days_back` days and rebuild index."""
    if engine is None or NewsItem is None:
        raise RuntimeError("Database engine or NewsItem model not configured (app.db).")
    now = datetime.utcnow()
    since = now - timedelta(days=days_back)
    items = load_news_from_db(since=since)
    print(f"[Reindex] Found {len(items)} items from last {days_back} days; rebuilding index.")
    rebuild_index_from_items(items)

# -------------------------
# MAIN RUN
# -------------------------
if __name__ == "__main__":
    print("[Startup] Loading embeddings and starting system...")
    load_embeddings()

    now = datetime.utcnow()
    try:
        news_24h = load_news_from_db(since=now - timedelta(hours=24)) if engine is not None else []
    except Exception as e:
        print("[Startup] Warning: failed to load last 24h from DB:", e)
        news_24h = []
    try:
        news_week = load_news_from_db(since=now - timedelta(days=7)) if engine is not None else []
    except Exception as e:
        print("[Startup] Warning: failed to load last week from DB:", e)
        news_week = []

    if news_week:
        print(f"[Startup] Processing {len(news_week)} items from last week for baseline.")
        baseline = process_news(news_week)
        export_dashboard_json(baseline)

    if news_24h:
        print(f"[Startup] Processing {len(news_24h)} items from last 24h.")
        results_24h = process_news(news_24h)
        export_dashboard_json(results_24h)

    start_live_updates()

    try:
        while True:
            time.sleep(60)
    except KeyboardInterrupt:
        print("[Shutdown] Interrupted by user. Exiting.")
        # attempt to persist final state
        try:
            save_embeddings()
        except Exception:
            pass
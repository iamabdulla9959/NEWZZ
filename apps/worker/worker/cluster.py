from __future__ import annotations

from collections import Counter
from datetime import datetime, timedelta, timezone
import math
import re
from typing import Any

from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from app.models import Article, FilteredOutAudit, StoryCluster, new_id

DEFAULT_THRESHOLD = 0.35
MIN_KEYWORD_OVERLAP = 2

STOPWORDS = {
    "a", "about", "above", "after", "again", "against", "all", "am", "an", "and",
    "any", "are", "aren't", "as", "at", "be", "because", "been", "before", "being",
    "below", "between", "both", "but", "by", "can't", "cannot", "could", "couldn't",
    "did", "didn't", "do", "does", "doesn't", "doing", "don't", "down", "during",
    "each", "few", "for", "from", "further", "had", "hadn't", "has", "hasn't",
    "have", "haven't", "having", "he", "he'd", "he'll", "he's", "her", "here",
    "here's", "hers", "herself", "him", "himself", "his", "how", "how's", "i",
    "i'd", "i'll", "i'm", "i've", "if", "in", "into", "is", "isn't", "it", "it's",
    "its", "itself", "let's", "me", "more", "most", "mustn't", "my", "myself",
    "no", "nor", "not", "of", "off", "on", "once", "only", "or", "other", "ought",
    "our", "ours", "ourselves", "out", "over", "own", "same", "shan't", "she",
    "she'd", "she'll", "she's", "should", "shouldn't", "so", "some", "such",
    "than", "that", "that's", "the", "their", "theirs", "them", "themselves",
    "then", "there", "there's", "these", "they", "they'd", "they'll", "they're",
    "they've", "this", "those", "through", "to", "too", "under", "until", "up",
    "very", "was", "wasn't", "we", "we'd", "we'll", "we're", "we've", "were",
    "weren't", "what", "what's", "when", "when's", "where", "where's", "which",
    "while", "who", "who's", "whom", "why", "why's", "with", "won't", "would",
    "wouldn't", "you", "you'd", "you'll", "you're", "you've", "your", "yours",
    "yourself", "yourselves", "says", "said", "new", "news", "will", "over",
}


def normalize(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip().lower()


def extract_significant_keywords(title: str) -> set[str]:
    """Extract significant keywords (>= 3 chars, not in stopword list)."""
    words = re.findall(r"\b[a-zA-Z0-9]{3,}\b", title.lower())
    return {w for w in words if w not in STOPWORDS}


def keyword_overlap_count(title_a: str, title_b: str) -> int:
    kw_a = extract_significant_keywords(title_a)
    kw_b = extract_significant_keywords(title_b)
    return len(kw_a & kw_b)


def cosine_sim(a: str, b: str) -> float:
    """Pure-Python L2-normalized TF-IDF cosine similarity (smooth IDF matching scikit-learn)."""
    toks_a = re.findall(r"(?u)\b\w\w+\b", normalize(a))
    toks_b = re.findall(r"(?u)\b\w\w+\b", normalize(b))
    if not toks_a or not toks_b:
        return 0.0
    tf_a = Counter(toks_a)
    tf_b = Counter(toks_b)
    vocab = set(tf_a) | set(tf_b)
    if not vocab:
        return 0.0
    # smooth_idf=True with N=2: idf = ln((1+2)/(1+df)) + 1.0
    idf_shared = 1.0
    idf_unique = math.log(3.0 / 2.0) + 1.0
    dot = 0.0
    norm_a = 0.0
    norm_b = 0.0
    for term in vocab:
        va = float(tf_a.get(term, 0))
        vb = float(tf_b.get(term, 0))
        idf = idf_shared if (va > 0.0 and vb > 0.0) else idf_unique
        wa = va * idf
        wb = vb * idf
        dot += wa * wb
        norm_a += wa * wa
        norm_b += wb * wb
    denom = math.sqrt(norm_a) * math.sqrt(norm_b)
    if denom <= 0.0:
        return 0.0
    score = dot / denom
    return 0.0 if math.isnan(score) else float(score)


_LOCATION_TOKENS = {
    "delhi", "new delhi", "mumbai", "bengaluru", "bangalore", "chennai", "hyderabad",
    "kolkata", "pune", "ahmedabad", "jaipur", "lucknow", "patna", "bhopal", "chandigarh",
    "kochi", "thiruvananthapuram", "guwahati", "bhubaneswar", "srinagar", "jammu",
    "telangana", "andhra pradesh", "tamil nadu", "karnataka", "kerala", "maharashtra",
    "gujarat", "rajasthan", "uttar pradesh", "bihar", "west bengal", "odisha", "assam",
    "punjab", "haryana", "madhya pradesh", "jharkhand", "chhattisgarh", "uttarakhand",
    "himachal pradesh", "goa", "manipur", "tripura", "meghalaya", "nagaland", "mizoram",
    "sikkim", "arunachal pradesh", "ladakh", "puducherry",
}


def extract_locations(text: str) -> set[str]:
    lower = normalize(text)
    found: set[str] = set()
    for loc in _LOCATION_TOKENS:
        if re.search(rf"\b{re.escape(loc)}\b", lower):
            found.add("bengaluru" if loc == "bangalore" else ("delhi" if loc == "new delhi" else loc))
    return found


def has_conflicting_locations(text_a: str, text_b: str) -> bool:
    """Block merging when both stories explicitly anchor to disjoint locations."""
    locs_a = extract_locations(text_a)
    locs_b = extract_locations(text_b)
    return bool(locs_a and locs_b and locs_a.isdisjoint(locs_b))


def extract_numeric_facts(text: str) -> dict[str, list[float]]:
    """Extract casualty and financial figures for conflict/update analysis (not merge blocking)."""
    facts: dict[str, list[float]] = {}
    lower = (text or "").lower()
    patterns = {
        "casualties": r"\b(\d+(?:\.\d+)?)\s+(?:injured|killed|dead|deaths|wounded|hospitalised|hospitalized)\b",
        "financial_crore": r"\b(?:rs\.?|inr|₹)?\s*(\d+(?:\.\d+)?)\s*(?:crore|cr|lakh|billion|million)\b",
        "percentage": r"\b(\d+(?:\.\d+)?)\s*%",
    }
    for key, pat in patterns.items():
        vals = [float(m.group(1)) for m in re.finditer(pat, lower)]
        if vals:
            facts[key] = vals
    return facts


def detect_cluster_numeric_conflict(text_a: str, text_b: str) -> list[str]:
    """Identify evolving or conflicting numbers across articles of the same event."""
    fa = extract_numeric_facts(text_a)
    fb = extract_numeric_facts(text_b)
    notes: list[str] = []
    for key in set(fa) & set(fb):
        va = fa[key]
        vb = fb[key]
        if set(va) != set(vb):
            notes.append(f"Updated or differing {key} figures ({va[0]:g} vs {vb[0]:g})")
    return notes


def same_event(a: str, b: str, threshold: float = DEFAULT_THRESHOLD) -> bool:
    if has_conflicting_locations(a, b):
        return False
    return cosine_sim(a, b) >= threshold


def is_postgres(db: Session) -> bool:
    """Detects whether the SQLAlchemy session is connected to PostgreSQL."""
    try:
        bind = db.get_bind()
        return getattr(bind.dialect, "name", "") == "postgresql"
    except Exception:
        return False


def compute_vector_similarity(
    db: Session,
    article: Article,
    candidate: Article,
    threshold: float = DEFAULT_THRESHOLD,
) -> tuple[bool, float]:
    """Calculates similarity between article and candidate.
    Uses pgvector's cosine_distance operator on Postgres if embeddings exist.
    Falls back to sklearn TF-IDF cosine similarity on SQLite (or if embeddings missing).
    """
    from worker.source_permissions import is_action_permitted

    a_src = getattr(article, "source", None)
    c_src = getattr(candidate, "source", None)
    embeddings_permitted = is_action_permitted(
        "embeddings",
        source_id=article.source_id,
        source_name=getattr(a_src, "name", None),
        url=article.url,
        rss_url=getattr(a_src, "rss_url", None),
        source_type=getattr(a_src, "source_type", None),
    ) and is_action_permitted(
        "embeddings",
        source_id=candidate.source_id,
        source_name=getattr(c_src, "name", None),
        url=candidate.url,
        rss_url=getattr(c_src, "rss_url", None),
        source_type=getattr(c_src, "source_type", None),
    )

    if (
        embeddings_permitted
        and is_postgres(db)
        and article.embedding is not None
        and candidate.embedding is not None
    ):
        from sqlalchemy import text as _sa_text
        has_pgvector = bool(
            db.execute(_sa_text("SELECT 1 FROM pg_extension WHERE extname = 'vector'")).scalar()
        )
        if has_pgvector:
            dist_expr = Article.embedding.cosine_distance(candidate.embedding)
            dist = db.query(dist_expr).filter(Article.id == article.id).scalar()
            if dist is not None:
                sim = 1.0 - float(dist)
                return sim >= threshold, sim

    # SQLite fallback path: sklearn TF-IDF cosine similarity
    article_text = f"{article.title}\n{article.raw_text}"
    candidate_text = f"{candidate.title}\n{candidate.raw_text}"
    sim = cosine_sim(article_text, candidate_text)
    return sim >= threshold, sim


def query_candidate_articles(
    db: Session,
    article: Article,
    window_hours: int = 24,
) -> list[Article]:
    """Step 3 Geographic Sharding:
    NEVER queries the full Article/StoryCluster table.
    Only queries articles sharing the same (category, state, district)
    AND published within the last 24 hours.
    """
    category = article.category or (article.source.category if article.source else None)
    state = article.state or (article.source.region if article.source else None)
    district = article.district

    now = datetime.now(timezone.utc)
    cutoff = now - timedelta(hours=window_hours)

    query = (
        db.query(Article)
        .filter(
            Article.id != article.id,
            Article.cluster_id.is_not(None),  # candidate must already belong to a cluster
        )
    )

    if category:
        from worker.ingest import canonicalize_article_category

        canon_cat = canonicalize_article_category(category)
        cat_equiv = {canon_cat, category.strip().lower()}
        if canon_cat == "tech":
            cat_equiv.add("technology")
        elif canon_cat == "international":
            cat_equiv.update({"world", "global"})
        query = query.filter(func.lower(Article.category).in_(list(cat_equiv)))
    if state:
        query = query.filter(func.lower(Article.state) == state.strip().lower())
    if district:
        query = query.filter(func.lower(Article.district) == district.strip().lower())

    # Published/ingested within last 24 hours
    query = query.filter(
        or_(
            Article.published_at >= cutoff,
            Article.ingested_at >= cutoff,
        )
    )

    return query.all()


def cluster_article(
    db: Session,
    article: Article,
    threshold: float = DEFAULT_THRESHOLD,
    log_filtered: bool = True,
    window_hours: int = 24,
) -> tuple[StoryCluster, int, int]:
    """Clusters a single article using:
    1. Geographic + time sharding (same category, state, district, last 24h)
    2. Cheap regex/keyword overlap pre-filter (>= 3 shared significant keywords)
       Dropping non-matches to 'filtered_out' audit table.
    3. Vector similarity only for survivors (pgvector on Postgres, sklearn on SQLite).

    Returns: (matched_cluster, sharded_candidates_count, vector_evaluated_count)
    """
    candidates = query_candidate_articles(db, article, window_hours=window_hours)
    sharded_count = len(candidates)
    vector_evaluated_count = 0

    matched_cluster: StoryCluster | None = None

    for candidate in candidates:
        shared_keywords = keyword_overlap_count(article.title, candidate.title)

        # Pre-filter check: drop if < 3 shared significant keywords
        if shared_keywords < MIN_KEYWORD_OVERLAP:
            if log_filtered:
                db.add(
                    FilteredOutAudit(
                        id=new_id(),
                        candidate_article_id=article.id,
                        comparison_article_id=candidate.id,
                        shared_keywords_count=shared_keywords,
                        reason="insufficient_keyword_overlap",
                    )
                )
            continue

        # Passed pre-filter: block merge if explicit locations are disjoint
        article_full = f"{article.title}\n{article.raw_text}"
        candidate_full = f"{candidate.title}\n{candidate.raw_text}"
        if has_conflicting_locations(article_full, candidate_full):
            if log_filtered:
                db.add(
                    FilteredOutAudit(
                        id=new_id(),
                        candidate_article_id=article.id,
                        comparison_article_id=candidate.id,
                        shared_keywords_count=shared_keywords,
                        reason="conflicting_location",
                    )
                )
            continue

        # Passed location check: run vector similarity comparison
        vector_evaluated_count += 1
        is_sim, _ = compute_vector_similarity(db, article, candidate, threshold=threshold)
        if is_sim:
            matched_cluster = db.query(StoryCluster).filter(StoryCluster.id == candidate.cluster_id).first()
            if matched_cluster:
                break

    if matched_cluster is None:
        matched_cluster = StoryCluster(id=new_id(), title_hint=article.title)
        db.add(matched_cluster)
        db.flush()

    article.cluster_id = matched_cluster.id
    db.flush()
    return matched_cluster, sharded_count, vector_evaluated_count

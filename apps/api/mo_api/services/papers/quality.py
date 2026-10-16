"""Hard filters and scores for paper candidates. Pure; no network and no clock."""

from __future__ import annotations

import math
import re
from collections.abc import Callable

from mo_api.adapters.paper_sources.merge import merge_records, same_paper
from mo_api.models.paper import PaperCandidate, PaperIds, normalize_title

# Weights and gates. Tuning belongs here.
W_REL, W_QUAL, W_EXPL, W_ROLE, W_SRC = 0.40, 0.20, 0.20, 0.10, 0.10
MIN_RELEVANCE = 0.35
PREDATORY_VENUE_PATTERNS = (
    r"international journal of advanced research in",
    r"\bijraset\b",
    r"\bijert\b",
    r"\bijsr\b",
    r"\bijcrt\b",
    r"\bjetir\b",
    r"\bijirt\b",
    r"\birjet\b",
)
NON_PAPER_TYPES = {"dataset", "paratext", "erratum", "editorial", "letter", "peer-review", "book"}
EXPLAIN_PATTERNS = (
    r"we show that",
    r"\bbecause\b",
    r"\bintuition",
    r"\binsight",
    r"we analy[sz]e",
    r"\bablation",
    r"\bwhy\b",
    r"trade-?off",
    r"\btheoretical",
    r"\bcomplexity\b",
    r"we prove",
    r"\bexplain",
)
SURVEY_PATTERNS = (r"\bsurvey\b", r"\breview\b", r"\boverview\b", r"\btutorial\b")
BENCH_PATTERNS = (
    r"\bbenchmark",
    r"empirical (study|evaluation)",
    r"\bcomparative\b",
    r"comparison of",
)
SOURCE_RELIABILITY = {
    "repo_citation": 1.0,
    "user_paper": 1.0,
    "citation_graph": 0.7,
    "keyword_search": 0.4,
}
REJECT_REASON_ZH = {
    "retracted": "已撤稿",
    "no_abstract_no_title": "缺标题或摘要",
    "off_topic": "和仓库主题无关",
    "low_quality_venue": "发表渠道质量存疑",
    "stale_preprint": "多年未正式发表且几乎无人引用",
    "non_paper": "不是研究论文",
    "too_short": "篇幅过短（摘要/海报）",
    "duplicate": "与已选论文重复",
    "weak_relevance": "相关性不够强",
    "low_score": "综合得分不够",
}
_VENUE_RANK = {"journal": 0, "conference": 1, "other": 2, "preprint": 3, "unknown": 4}
_SHORT_PAGES = 4
_STALE_YEARS = 3
_STALE_CITATIONS = 5


def hard_reject(candidate: PaperCandidate, anchors: list[str], *, this_year: int) -> str | None:
    """Return a reason code, or None. Protected candidates are only checked for H1 and H2."""
    record = candidate.record
    if record.is_retracted:
        return "retracted"
    if not (record.title or "").strip() or not (record.abstract or "").strip():
        return "no_abstract_no_title"
    if candidate.protected:
        return None
    blob = f"{record.title}\n{record.abstract}"
    if not _anchor_hits(blob, anchors):
        return "off_topic"
    venue = record.venue or ""
    if any(re.search(pattern, venue, re.IGNORECASE) for pattern in PREDATORY_VENUE_PATTERNS):
        return "low_quality_venue"
    if not venue.strip() and not record.ids.arxiv_id:
        return "low_quality_venue"
    age = this_year - record.year if record.year is not None else 0
    citations = record.cited_by_count or 0
    if (
        record.venue_type == "preprint"
        and age > _STALE_YEARS
        and citations < _STALE_CITATIONS
        and candidate.origin != "repo_citation"
    ):
        return "stale_preprint"
    types = {item.casefold() for item in record.publication_types}
    if types & NON_PAPER_TYPES:
        return "non_paper"
    pages = candidate.signals.get("pages")
    if isinstance(pages, (int, float)) and not isinstance(pages, bool) and pages < _SHORT_PAGES:
        return "too_short"
    return None


def relevance(
    candidate: PaperCandidate,
    anchors: list[str],
    repo_text_vec: list[float] | None,
    cand_vec: list[float] | None,
) -> tuple[float, dict]:
    """S1. Repo citations are 1. Missing embeddings fall back to the lexical score."""
    title_hits = _anchor_hits(candidate.record.title, anchors)
    abstract_hits = _anchor_hits(candidate.record.abstract, anchors)
    if title_hits:
        lexical = 1.0
    elif abstract_hits:
        lexical = min(1.0, len(abstract_hits) / 3)
    else:
        lexical = 0.0
    info: dict = {
        "lex": lexical,
        "emb": -1.0,
        "title_hits": title_hits,
        "abstract_hits": abstract_hits,
        "anchors_hit": title_hits or abstract_hits,
    }
    if candidate.origin == "repo_citation" and candidate.protected:
        info["s1"] = 1.0
        return 1.0, info
    if repo_text_vec is not None and cand_vec is not None:
        semantic = _clip((_cosine(repo_text_vec, cand_vec) - 0.2) / 0.4, 0.0, 1.0)
        info["emb"] = semantic
        score = 0.6 * lexical + 0.4 * semantic
    else:
        score = lexical
    info["s1"] = score
    return score, info


def quality(candidate: PaperCandidate, *, this_year: int) -> float:
    """S2. Citations are normalized by age; year None counts as this_year."""
    record = candidate.record
    if record.venue_type in {"journal", "conference"}:
        base = 0.6
    elif record.venue_type == "preprint":
        base = 0.3
    else:
        base = 0.0
    year = record.year if record.year is not None else this_year
    annual = (record.cited_by_count or 0) / max(1, this_year - year + 1)
    citation_term = min(0.4, math.log1p(annual) / math.log1p(50) * 0.4)
    bonus = 0.1 if (record.influential_citations or 0) >= 10 else 0.0
    return min(1.0, base + citation_term + bonus)


def explanatory(candidate: PaperCandidate, role: str) -> float:
    """S3. A survey is 0.8; otherwise the share of explanation patterns in the abstract."""
    if role == "survey":
        return 0.8
    abstract = candidate.record.abstract or ""
    matched = sum(1 for pattern in EXPLAIN_PATTERNS if re.search(pattern, abstract, re.IGNORECASE))
    return min(1.0, matched / 3)


def classify_role(candidate: PaperCandidate, method_names: list[str]) -> str:
    """original, then survey, then benchmark, otherwise related."""
    title = candidate.record.title or ""
    title_norm = normalize_title(title)
    if candidate.protected and candidate.signals.get("primary"):
        return "original"
    for name in method_names:
        token = normalize_title(name)
        if token and token in title_norm:
            return "original"
    type_blob = " ".join(candidate.record.publication_types).casefold()
    if any(re.search(pattern, title, re.IGNORECASE) for pattern in SURVEY_PATTERNS) or "review" in type_blob:
        return "survey"
    if _is_benchmark(candidate, method_names):
        return "benchmark"
    return "related"


def score_candidates(
    candidates: list[PaperCandidate],
    anchors: list[str],
    method_names: list[str],
    *,
    embed: Callable[[list[str]], list[list[float]]] | None = None,
    repo_text: str = "",
    this_year: int,
    min_score: float,
) -> list[PaperCandidate]:
    """Drop duplicate preprints into the formal record, then reject or score each candidate."""
    unique, duplicates = _dedupe(candidates)
    repo_vec, vectors = _embed_all(embed, repo_text, unique)
    scored: list[PaperCandidate] = []
    for index, candidate in enumerate(unique):
        cand_vec = vectors[index] if vectors is not None else None
        scored.append(
            _score_one(
                candidate,
                anchors,
                method_names,
                repo_vec=repo_vec,
                cand_vec=cand_vec,
                this_year=this_year,
                min_score=min_score,
            )
        )
    for duplicate in duplicates:
        s1, info = relevance(duplicate, anchors, None, None)
        signals = {**duplicate.signals, **info, "s1": s1}
        scored.append(duplicate.model_copy(update={"rejected": "duplicate", "signals": signals, "score": 0.0}))
    return scored


def _score_one(
    candidate: PaperCandidate,
    anchors: list[str],
    method_names: list[str],
    *,
    repo_vec,
    cand_vec,
    this_year: int,
    min_score: float,
) -> PaperCandidate:
    code = hard_reject(candidate, anchors, this_year=this_year)
    s1, info = relevance(candidate, anchors, repo_vec, cand_vec)
    if code:
        return candidate.model_copy(
            update={"rejected": code, "score": 0.0, "signals": {**candidate.signals, **info, "s1": s1}}
        )
    role = classify_role(candidate, method_names)
    s2 = quality(candidate, this_year=this_year)
    s3 = explanatory(candidate, role)
    s4 = 1.0 if role in {"original", "survey", "benchmark"} else 0.3
    s5 = SOURCE_RELIABILITY.get(candidate.origin, 0.4)
    total = W_REL * s1 + W_QUAL * s2 + W_EXPL * s3 + W_ROLE * s4 + W_SRC * s5
    rejected = None
    if not candidate.protected and s1 < MIN_RELEVANCE:
        rejected = "weak_relevance"
    elif not candidate.protected and total < min_score:
        rejected = "low_score"
    signals = {**candidate.signals, **info, "s1": s1, "s2": s2, "s3": s3, "s4": s4, "s5": s5, "role": role}
    return candidate.model_copy(update={"score": total, "signals": signals, "rejected": rejected})


def _dedupe(candidates: list[PaperCandidate]) -> tuple[list[PaperCandidate], list[PaperCandidate]]:
    kept: list[PaperCandidate] = []
    duplicates: list[PaperCandidate] = []
    for candidate in candidates:
        match_at = next(
            (index for index, item in enumerate(kept) if same_paper(item.record, candidate.record)),
            None,
        )
        if match_at is None:
            kept.append(candidate)
            continue
        kept[match_at] = _merge_pair(kept[match_at], candidate)
        duplicates.append(candidate)
    return kept, duplicates


def _merge_pair(left: PaperCandidate, right: PaperCandidate) -> PaperCandidate:
    winner = left if _reliability(left) >= _reliability(right) else right
    formal = left.record if _venue_rank(left.record.venue_type) <= _venue_rank(right.record.venue_type) else right.record
    merged = merge_records([left.record, right.record])
    record = merged.model_copy(
        update={
            "ids": PaperIds(
                arxiv_id=left.record.ids.arxiv_id or right.record.ids.arxiv_id,
                doi=formal.ids.doi or merged.ids.doi,
                openalex_id=merged.ids.openalex_id,
                s2_id=merged.ids.s2_id,
            ),
            "venue": formal.venue or merged.venue,
            "venue_type": formal.venue_type,
            "year": formal.year if formal.year is not None else merged.year,
        }
    )
    return winner.model_copy(
        update={"record": record, "protected": left.protected or right.protected}
    )


def _embed_all(embed, repo_text: str, candidates: list[PaperCandidate]):
    if embed is None or not candidates:
        return None, None
    texts = [repo_text] + [f"{item.record.title}\n{item.record.abstract}" for item in candidates]
    try:
        vectors = embed(texts)
    except Exception:
        return None, None
    if not isinstance(vectors, list) or len(vectors) != len(texts):
        return None, None
    return vectors[0], vectors[1:]


def _anchor_hits(text: str, anchors: list[str]) -> list[str]:
    blob = (text or "").casefold()
    hits: list[str] = []
    seen: set[str] = set()
    for anchor in anchors:
        token = (anchor or "").strip()
        key = token.casefold()
        if len(key) < 2 or key in seen or key not in blob:
            continue
        seen.add(key)
        hits.append(token)
    return hits


def _is_benchmark(candidate: PaperCandidate, method_names: list[str]) -> bool:
    blob = f"{candidate.record.title}\n{candidate.record.abstract}"
    if not any(re.search(pattern, blob, re.IGNORECASE) for pattern in BENCH_PATTERNS):
        return False
    abstract = (candidate.record.abstract or "").casefold()
    if "we evaluate" in abstract:
        return True
    hits = 0
    for name in method_names:
        token = name.strip().casefold()
        if token and token in abstract:
            hits += 1
    return hits >= 2


def _reliability(candidate: PaperCandidate) -> float:
    return SOURCE_RELIABILITY.get(candidate.origin, 0.0)


def _venue_rank(venue_type: str) -> int:
    return _VENUE_RANK.get(venue_type, 4)


def _cosine(left: list[float], right: list[float]) -> float:
    if not left or not right or len(left) != len(right):
        return 0.0
    dot = sum(a * b for a, b in zip(left, right, strict=True))
    left_norm = math.sqrt(sum(a * a for a in left))
    right_norm = math.sqrt(sum(b * b for b in right))
    if left_norm == 0 or right_norm == 0:
        return 0.0
    return dot / (left_norm * right_norm)


def _clip(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))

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
    "predates_repo": "发表时间早于仓库创建",
    "duplicate": "与已选论文重复",
    "weak_relevance": "相关性不够强",
    "low_score": "综合得分不够",
}
_VENUE_RANK = {"journal": 0, "conference": 1, "other": 2, "preprint": 3, "unknown": 4}
_SHORT_PAGES = 4
_STALE_YEARS = 3
_STALE_CITATIONS = 5


def hard_reject(
    candidate: PaperCandidate,
    anchors: list[str],
    *,
    this_year: int,
    repo_year: int | None = None,
    domain_terms: list[str] | None = None,
) -> str | None:
    """Return a reason code, or None. Protected candidates are only checked for H1 and H2."""
    record = candidate.record
    if record.is_retracted:
        return "retracted"
    if not (record.title or "").strip() or not (record.abstract or "").strip():
        return "no_abstract_no_title"
    if candidate.protected:
        return None
    blob = f"{record.title}\n{record.abstract}"
    venue = record.venue or ""
    if any(re.search(pattern, venue, re.IGNORECASE) for pattern in PREDATORY_VENUE_PATTERNS):
        return "low_quality_venue"
    if not _anchor_hits(blob, anchors) and not _field_survey_or_benchmark(candidate, domain_terms):
        return "off_topic"
    if repo_year is not None and record.year is not None and record.year < repo_year - 1:
        return "predates_repo"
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


def _field_survey_or_benchmark(candidate: PaperCandidate, domain_terms: list[str] | None) -> bool:
    """A survey/benchmark of the repo's field may skip the name anchor if it shares >=2 domain terms.

    Domain terms come from the task goal, never from README prose; the embedding cut still applies.
    """
    title = candidate.record.title or ""
    if not any(re.search(p, title, re.IGNORECASE) for p in (*SURVEY_PATTERNS, *BENCH_PATTERNS)):
        return False
    blob = f"{title}\n{candidate.record.abstract}"
    return len(_anchor_hits(blob, list(domain_terms or []))) >= 2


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
        cos = _cosine(repo_text_vec, cand_vec)
        semantic = _clip((cos - 0.2) / 0.4, 0.0, 1.0)
        info["emb"] = semantic
        info["cos"] = cos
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


APPLICATION_CUES = (
    r"\bappl(?:y|ied|ication|ications)\b",
    r"\bcase study\b",
    r"\bdetect(?:ion|ing)?\b",
    r"\bdiagnos",
    r"\bmonitor",
    r"\brecogni[sz]",
    r"\bbased on\b",
    r"\busing\b",
    r"\bsystem for\b",
)


def classify_role(candidate: PaperCandidate, method_names: list[str], anchors: list[str] | None = None) -> str:
    """original, survey, benchmark, application, otherwise related.

    'original' needs the repo's own primary citation; the model name in a title is not enough.
    """
    title = candidate.record.title or ""
    if candidate.protected and candidate.signals.get("primary"):
        return "original"
    types = {item.casefold() for item in candidate.record.publication_types}
    type_blob = " ".join(types)
    if any(re.search(pattern, title, re.IGNORECASE) for pattern in SURVEY_PATTERNS) or "review" in type_blob:
        return "survey"
    if _is_benchmark(candidate, method_names):
        return "benchmark"
    blob = f"{title}\n{candidate.record.abstract}"
    if anchors and _anchor_hits(blob, anchors) and any(
        re.search(pattern, blob, re.IGNORECASE) for pattern in APPLICATION_CUES
    ):
        return "application"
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
    embed_keep_ratio: float = 0.6,
    repo_year: int | None = None,
    domain_terms: list[str] | None = None,
) -> list[PaperCandidate]:
    """Drop duplicate preprints into the formal record, then reject or score each candidate."""
    unique, duplicates = _dedupe(candidates)
    repo_vec, vectors = _embed_all(embed, repo_text, unique)
    eligible = {
        index
        for index, item in enumerate(unique)
        if hard_reject(item, anchors, this_year=this_year, repo_year=repo_year, domain_terms=domain_terms) is None
    }
    emb_drop, emb_rank = _relative_embedding_cut(unique, repo_vec, vectors, embed_keep_ratio, eligible)
    scored: list[PaperCandidate] = []
    for index, candidate in enumerate(unique):
        cand_vec = vectors[index] if vectors is not None else None
        item = _score_one(
            candidate,
            anchors,
            method_names,
            repo_vec=repo_vec,
            cand_vec=cand_vec,
            this_year=this_year,
            min_score=min_score,
            repo_year=repo_year,
            domain_terms=domain_terms,
            emb_drop=index in emb_drop,
            emb_active=vectors is not None,
        )
        if index in emb_rank:
            item.signals["emb_rank"] = emb_rank[index]
        scored.append(item)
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
    repo_year: int | None = None,
    domain_terms: list[str] | None = None,
    emb_drop: bool = False,
    emb_active: bool = False,
) -> PaperCandidate:
    code = hard_reject(candidate, anchors, this_year=this_year, repo_year=repo_year, domain_terms=domain_terms)
    s1, info = relevance(candidate, anchors, repo_vec, cand_vec)
    if not code and not info["anchors_hit"] and not candidate.protected:
        # placed in the field by goal terms (survey/benchmark), not by the repo name
        info["via_domain_terms"] = 1.0
        s1 = max(s1, MIN_RELEVANCE)
        info["s1"] = s1
    if not code and _homonym_only(candidate, info, anchors, domain_terms):
        code = "off_topic"
    if code:
        return candidate.model_copy(
            update={"rejected": code, "score": 0.0, "signals": {**candidate.signals, **info, "s1": s1}}
        )
    role = classify_role(candidate, method_names, anchors)
    s2 = quality(candidate, this_year=this_year)
    s3 = explanatory(candidate, role)
    s4 = 1.0 if role in {"original", "survey", "benchmark"} else (0.5 if role == "application" else 0.3)
    s5 = SOURCE_RELIABILITY.get(candidate.origin, 0.4)
    total = W_REL * s1 + W_QUAL * s2 + W_EXPL * s3 + W_ROLE * s4 + W_SRC * s5
    rejected = None
    if not candidate.protected and emb_active and emb_drop:
        # per-run relative cut: scores cluster, so a fixed absolute threshold is meaningless
        rejected = "weak_relevance"
    elif not candidate.protected and not emb_active and s1 < MIN_RELEVANCE:
        rejected = "weak_relevance"
    elif not candidate.protected and total < min_score:
        rejected = "low_score"
    signals = {**candidate.signals, **info, "s1": s1, "s2": s2, "s3": s3, "s4": s4, "s5": s5, "role": role}
    return candidate.model_copy(update={"score": total, "signals": signals, "rejected": rejected})


def _relative_embedding_cut(unique, repo_vec, vectors, keep_ratio: float, eligible: set[int]):
    """Rank non-protected candidates by cosine to the repo text; drop the bottom share.

    Needs at least 4 candidates to rank; otherwise nothing is cut here.
    """
    if repo_vec is None or vectors is None:
        return set(), {}
    pairs = [
        (index, _cosine(repo_vec, vectors[index]))
        for index, item in enumerate(unique)
        if not item.protected and index in eligible
    ]
    pairs.sort(key=lambda pair: pair[1], reverse=True)
    ranks = {index: rank + 1 for rank, (index, _cos) in enumerate(pairs)}
    if len(pairs) < 4:
        return set(), ranks
    keep = max(1, math.ceil(len(pairs) * keep_ratio))
    return {index for index, _cos in pairs[keep:]}, ranks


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


def _homonym_only(candidate: PaperCandidate, info: dict, anchors: list[str], domain_terms: list[str] | None) -> bool:
    """A keyword hit on the bare repo name alone, with none of the user's topic words.

    "darknet" is also a network-monitoring term: cyber-security surveys matched the
    pjreddie/darknet repo by name only (and the embedding cut kept them, 0.75 cos).
    When the goal names the field ("YOLO"), a search hit must mention it too.
    """
    if candidate.protected or candidate.origin != "keyword_search" or not anchors:
        return False
    repo = anchors[0].casefold()
    hits = {h.casefold() for h in info.get("anchors_hit") or []}
    if hits != {repo}:
        return False
    topic = [t for t in (domain_terms or []) if len(t) >= 3 and t.casefold() not in {a.casefold() for a in anchors}]
    if not topic:
        return False
    blob = f"{candidate.record.title}\n{candidate.record.abstract}"
    return not _anchor_hits(blob, topic)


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
    """A benchmark compares several methods. One domain application of a model is not one."""
    title = candidate.record.title or ""
    blob = f"{title}\n{candidate.record.abstract}"
    if not any(re.search(pattern, blob, re.IGNORECASE) for pattern in BENCH_PATTERNS):
        return False
    if any(re.search(pattern, title, re.IGNORECASE) for pattern in BENCH_PATTERNS):
        return True
    if any(re.search(pattern, title, re.IGNORECASE) for pattern in APPLICATION_CUES):
        return False  # e.g. "Vehicle detection with X": an application, labelled as such
    abstract = (candidate.record.abstract or "").casefold()
    hits = sum(1 for name in method_names if name.strip() and name.strip().casefold() in abstract)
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

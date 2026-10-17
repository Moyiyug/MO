"""Choose papers per repository and explain the choice in Chinese. No model calls."""

from __future__ import annotations

import math
import re

from mo_api.models.paper import PaperCandidate, PaperPick
from mo_api.services.papers.quality import REJECT_REASON_ZH

ROLE_ZH = {
    "original": "原始论文",
    "survey": "综述",
    "benchmark": "基准评测",
    "application": "应用案例",
    "related": "相关工作",
}
_ROLE_ORDER = ("original", "survey", "benchmark")
_PREVIEW_LIMIT = 10


def build_reason(
    candidate: PaperCandidate,
    role: str,
    anchors_hit: list[str],
    *,
    this_year: int,
) -> str:
    """"{角色}：{来源}；{相关性}；{质量}"，at most 200 characters."""
    text = (
        f"{ROLE_ZH.get(role, ROLE_ZH['related'])}："
        f"{_source_phrase(candidate)}；"
        f"{_relevance_phrase(candidate, anchors_hit)}；"
        f"{_quality_phrase(candidate, this_year)}"
    )
    return text[:200]


def select_papers(
    scored_by_repo: dict[str, list[PaperCandidate]],
    *,
    per_repo: int,
    total: int,
    this_year: int,
) -> tuple[list[PaperPick], list[dict]]:
    """Pick roles within each repo, then keep `total` papers. Protected originals stay."""
    chosen: list[tuple[str, PaperCandidate]] = []
    for repo_url, candidates in scored_by_repo.items():
        for candidate in _choose_repo(candidates, per_repo):
            chosen.append((repo_url, candidate))
    kept_keys = _keys_within_total(chosen, total)
    picks: list[PaperPick] = []
    for repo_url, candidate in chosen:
        if candidate.record.ids.key not in kept_keys:
            continue
        role = str(candidate.signals.get("role") or "related")
        hits = list(candidate.signals.get("anchors_hit") or [])
        picks.append(
            PaperPick(
                paper_key=candidate.record.ids.key,
                role=role if role in ROLE_ZH else "related",
                repo_url=repo_url,
                score=candidate.score,
                reason=build_reason(candidate, role, hits, this_year=this_year),
                origin=candidate.origin,
                signals=_clean_signals(candidate.signals),
            )
        )
    preview = _preview(scored_by_repo, {pick.paper_key for pick in picks})
    return picks, preview


def _clean_signals(signals: dict) -> dict:
    keep: dict = {}
    for key, value in signals.items():
        if isinstance(value, (int, float, str, bool)) or value is None:
            keep[key] = round(value, 4) if isinstance(value, float) else value
        elif isinstance(value, list) and all(isinstance(item, str) for item in value):
            keep[key] = value[:6]
    return keep


def _choose_repo(candidates: list[PaperCandidate], per_repo: int) -> list[PaperCandidate]:
    usable = [item for item in candidates if item.rejected is None]
    grouped: dict[str, list[PaperCandidate]] = {role: [] for role in (*_ROLE_ORDER, "application", "related")}
    for candidate in usable:
        role = str(candidate.signals.get("role") or "related")
        grouped.setdefault(role, []).append(candidate)
    for group in grouped.values():
        group.sort(key=lambda item: item.score, reverse=True)
    chosen: list[PaperCandidate] = []
    protected = [item for item in grouped.get("original", []) if item.protected]
    if protected:
        # every protected (the repo's own) paper stays, best first, within the per-repo cap
        chosen.extend(sorted(protected, key=lambda item: item.score, reverse=True))
    elif grouped.get("original"):
        chosen.append(grouped["original"][0])
    for role in ("survey", "benchmark"):
        if grouped.get(role):
            chosen.append(grouped[role][0])
    seen = {id(item) for item in chosen}
    for candidate in [*grouped.get("application", []), *grouped.get("related", [])]:
        if len(chosen) >= per_repo:
            break
        if id(candidate) in seen:
            continue
        chosen.append(candidate)
    if per_repo < 1:
        return []
    return chosen[:per_repo]


def _keys_within_total(chosen: list[tuple[str, PaperCandidate]], total: int) -> set[str]:
    best: dict[str, PaperCandidate] = {}
    for _repo, candidate in chosen:
        key = candidate.record.ids.key
        current = best.get(key)
        if current is None or candidate.score > current.score or (candidate.protected and not current.protected):
            best[key] = candidate
    ranked = sorted(
        best.values(),
        key=lambda item: (not item.protected, -item.score, item.record.ids.key),
    )
    if total < 0:
        total = 0
    protected = [item.record.ids.key for item in ranked if item.protected]
    rest = [item.record.ids.key for item in ranked if not item.protected]
    if len(protected) >= total:
        return set(protected)
    return set(protected + rest[: total - len(protected)])


def _preview(scored_by_repo: dict[str, list[PaperCandidate]], kept_keys: set[str]) -> list[dict]:
    rows: dict[str, tuple[float, dict]] = {}
    for candidates in scored_by_repo.values():
        for candidate in candidates:
            if candidate.rejected is None:
                continue
            key = candidate.record.ids.key
            if key in kept_keys:
                continue
            score = float(candidate.signals.get("s1") or 0.0)
            code = str(candidate.rejected)
            row = {
                "title": candidate.record.title,
                "reason_code": code,
                "reason_zh": REJECT_REASON_ZH.get(code, code),
                "signals": _clean_signals(candidate.signals),
            }
            current = rows.get(key)
            if current is None or score > current[0]:
                rows[key] = (score, row)
    ordered = sorted(rows.values(), key=lambda item: item[0], reverse=True)
    return [row for _score, row in ordered[:_PREVIEW_LIMIT]]


def _source_phrase(candidate: PaperCandidate) -> str:
    detail = candidate.origin_detail or ""
    if candidate.origin == "repo_citation":
        match = re.search(r"(.+)#L(\d+)\s*$", detail)
        if match:
            return f"仓库 {match.group(1)} 第 {match.group(2)} 行直接引用"
        return "仓库直接引用"
    if candidate.origin == "citation_graph":
        if detail.startswith("cited by"):
            return "被仓库原始论文引用"
        return "引用了仓库原始论文"
    if candidate.origin == "keyword_search":
        return "按仓库主题检索得到"
    return "其他来源"


def _relevance_phrase(candidate: PaperCandidate, anchors_hit: list[str]) -> str:
    title = (candidate.record.title or "").casefold()
    title_hits = [anchor for anchor in anchors_hit if anchor and anchor.casefold() in title]
    if title_hits:
        word = re.search(r"[\w\-]*" + re.escape(title_hits[0]) + r"[\w\-]*", candidate.record.title or "", re.IGNORECASE)
        return f"标题含 {word.group(0) if word else title_hits[0]}"
    words = [anchor for anchor in anchors_hit if anchor][:3]
    if not words:
        return "摘要未点名方法"
    return "摘要提到 " + "、".join(words)


def _quality_phrase(candidate: PaperCandidate, this_year: int) -> str:
    record = candidate.record
    year = record.year if record.year is not None else this_year
    annual = _round_half_up((record.cited_by_count or 0) / max(1, this_year - year + 1))
    if record.venue_type == "preprint":
        text = f"arXiv 预印本，年均被引 {annual} 次"
    else:
        venue = record.venue or "来源未标明"
        year_text = str(record.year) if record.year is not None else ""
        text = f"{venue} {year_text}，年均被引 {annual} 次".replace("  ，", "，")
    influential = record.influential_citations or 0
    if influential >= 10:
        text += f"，高影响引用 {influential} 次"
    return text


def _round_half_up(value: float) -> int:
    return int(math.floor(value + 0.5))


def enough_papers(cards, *, min_good: int) -> bool:
    """宁缺毋滥: keep the chapter only with enough real (non-template) cards, or the repo's own paper."""
    good = [card for card in cards if card.status != "template"]
    return len(good) >= max(1, min_good)

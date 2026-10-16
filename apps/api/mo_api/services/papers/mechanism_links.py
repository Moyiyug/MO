"""Link verified paper quotes to mechanism steps in the same repository."""

from __future__ import annotations

import re
from dataclasses import dataclass

from mo_api.models.mechanism import MechanismExplainer, RepoMechanism
from mo_api.models.paper import PaperCard, StepPaperLink
from mo_api.services.papers.queries import split_identifier

GENERIC = {
    "init",
    "self",
    "data",
    "value",
    "index",
    "list",
    "size",
    "node",
    "file",
    "get",
    "set",
    "run",
    "call",
    "main",
    "build",
    "query",
    "return",
}


def step_terms(step) -> set[str]:
    """Lowercase words from the title, symbols, and parameter names."""
    words: list[str] = []
    words.extend(split_identifier(getattr(step, "title", "") or ""))
    for loc in getattr(step, "locations", []) or []:
        words.extend(split_identifier(getattr(loc, "symbol", "") or ""))
    for name in getattr(step, "params", []) or []:
        words.extend(split_identifier(str(name or "")))
    return {word for word in words if len(word) >= 4 and word not in GENERIC}


def link_steps(mechanism, picks, cards, *, max_per_step=1, max_per_paper=3) -> list[StepPaperLink]:
    """Keep the strongest paper per step, then at most a few steps per paper."""
    repos = _repos(mechanism)
    if not repos or not picks or not cards:
        return []
    by_key = {card.paper_key: card for card in cards}
    candidates: list[_Hit] = []
    for repo in repos:
        steps = [step for path in repo.paths for step in path.steps]
        repo_picks = [pick for pick in picks if _same_repo(pick.repo_url, repo.source_uri)]
        for step in steps:
            words = step_terms(step)
            raw_ids = _raw_identifiers(step)
            if not words and not raw_ids:
                continue
            best_for_paper: dict[str, _Hit] = {}
            for pick in repo_picks:
                card = by_key.get(pick.paper_key)
                if card is None:
                    continue
                hit = _match(repo.source_uri, step, card, words, raw_ids)
                if hit is None:
                    continue
                current = best_for_paper.get(hit.paper_key)
                if current is None or (hit.score, hit.paper_key) > (current.score, current.paper_key):
                    best_for_paper[hit.paper_key] = hit
            candidates.extend(best_for_paper.values())
    chosen = _cap(candidates, max_per_step=max_per_step, max_per_paper=max_per_paper)
    return [
        StepPaperLink(
            repo_url=item.repo_url,
            step_id=item.step_id,
            paper_key=item.paper_key,
            matched_terms=item.terms,
            quote=item.quote[:300],
        )
        for item in chosen
    ]


@dataclass
class _Hit:
    repo_url: str
    step_id: str
    paper_key: str
    score: int
    terms: list[str]
    quote: str
    order: int


def _repos(mechanism) -> list[RepoMechanism]:
    if mechanism is None:
        return []
    if isinstance(mechanism, MechanismExplainer):
        return list(mechanism.repos)
    if isinstance(mechanism, RepoMechanism):
        return [mechanism]
    if isinstance(mechanism, (list, tuple)):
        return [item for item in mechanism if isinstance(item, RepoMechanism)]
    return []


def _raw_identifiers(step) -> list[str]:
    found: list[str] = []
    seen: set[str] = set()
    for loc in getattr(step, "locations", []) or []:
        symbol = (getattr(loc, "symbol", "") or "").strip()
        if symbol and symbol.casefold() not in seen:
            seen.add(symbol.casefold())
            found.append(symbol)
    for name in getattr(step, "params", []) or []:
        text = str(name or "").strip()
        if text and text.casefold() not in seen:
            seen.add(text.casefold())
            found.append(text)
    return found


def _match(repo_url: str, step, card: PaperCard, words: set[str], raw_ids: list[str]) -> _Hit | None:
    fields = []
    for field in (card.method, card.rationale):
        if field is None or not field.verified or not (field.quote or "").strip():
            continue
        fields.append(field)
    if not fields:
        return None
    per_field = [(field, _hits(words, raw_ids, field.quote)) for field in fields]
    combined: dict[str, str] = {}
    for _, hits in per_field:
        for key, label in hits.items():
            current = combined.get(key)
            if current is None or len(label) > len(current):
                combined[key] = label
    text = " ".join(field.quote for field, _ in per_field)
    if not _qualifies(combined, raw_ids, text):
        return None
    field, hits = max(per_field, key=lambda item: (len(item[1]), len(item[0].quote or "")))
    terms = [combined[key] for key in sorted(combined)]
    return _Hit(
        repo_url=repo_url,
        step_id=step.step_id,
        paper_key=card.paper_key,
        score=len(combined),
        terms=terms,
        quote=field.quote,
        order=int(getattr(step, "order", 0) or 0),
    )


def _hits(words: set[str], raw_ids: list[str], quote: str) -> dict[str, str]:
    tokens = set(split_identifier(quote))
    found = {word: word for word in words & tokens}
    for ident in raw_ids:
        key = ident.casefold()
        if key in GENERIC or not _appears(ident, quote):
            continue
        current = found.get(key)
        if current is None or len(ident) > len(current):
            found[key] = ident
    return found


def _qualifies(hits: dict[str, str], raw_ids: list[str], quote: str) -> bool:
    if len(hits) >= 2:
        return True
    return any(len(ident) >= 8 and ident.casefold() not in GENERIC and _appears(ident, quote) for ident in raw_ids)


def _appears(ident: str, text: str) -> bool:
    if not ident or not text:
        return False
    pattern = rf"(?<![A-Za-z0-9_]){re.escape(ident)}(?![A-Za-z0-9_])"
    return re.search(pattern, text, flags=re.IGNORECASE) is not None


def _same_repo(left: str, right: str) -> bool:
    return _norm(left) == _norm(right) and _norm(left) != ""


def _norm(url: str) -> str:
    text = (url or "").strip().rstrip("/")
    if text.casefold().endswith(".git"):
        text = text[:-4]
    return text.casefold()


def _cap(candidates: list[_Hit], *, max_per_step: int, max_per_paper: int) -> list[_Hit]:
    by_step: dict[tuple[str, str], list[_Hit]] = {}
    for item in candidates:
        by_step.setdefault((_norm(item.repo_url), item.step_id), []).append(item)
    per_step: list[_Hit] = []
    for group in by_step.values():
        group.sort(key=lambda item: (-item.score, item.paper_key, item.order))
        per_step.extend(group[: max(0, max_per_step)])
    by_paper: dict[tuple[str, str], list[_Hit]] = {}
    for item in per_step:
        by_paper.setdefault((_norm(item.repo_url), item.paper_key), []).append(item)
    chosen: list[_Hit] = []
    for group in by_paper.values():
        group.sort(key=lambda item: (-item.score, item.order, item.step_id))
        chosen.extend(group[: max(0, max_per_paper)])
    chosen.sort(key=lambda item: (item.repo_url, item.order, item.step_id, item.paper_key))
    return chosen

"""Program-built paper queries, plus at most one model fill-in. No network."""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass
from pathlib import Path

from mo_api.services.mechanism.run import CallBudget
from mo_api.workflows.nodes.repo_discovery_brief import sanitize_fill_in_query

logger = logging.getLogger(__name__)

_PROMPT_PATH = Path(__file__).resolve().parent.parent.parent / "prompts" / "papers" / "query_fill.md"
_MAX_FILL = 3
_MAX_QUERY_CHARS = 80

_README_PREFIXES = (
    "official implementation of",
    "pytorch implementation of",
    "unofficial implementation of",
    "a pytorch implementation of",
    "an official implementation of",
    "code for",
    "implementation of",
)

_STOPWORDS = frozenset(
    {
        "a",
        "an",
        "the",
        "of",
        "for",
        "and",
        "or",
        "to",
        "in",
        "on",
        "with",
        "from",
        "by",
        "this",
        "that",
        "is",
        "are",
        "be",
        "as",
        "at",
        "into",
        "via",
        "using",
        "how",
        "what",
        "when",
        "which",
        "we",
        "our",
        "their",
        "its",
        "than",
        "versus",
        "between",
        "about",
        "over",
        "under",
        "not",
        "code",
        "implementation",
        "official",
        "pytorch",
        "unofficial",
    }
)

_CAMEL = re.compile(r"[A-Z]+(?=[A-Z][a-z])|[A-Z]?[a-z]+|[A-Z]+|\d+")
_ENGLISH = re.compile(r"[A-Za-z]{4,}")

QUERY_FILL_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["queries"],
    "properties": {
        "queries": {"type": "array", "items": {"type": "string"}},
    },
}


@dataclass
class QueryContext:
    repo_url: str
    repo_name: str
    readme_title: str | None
    goal: str
    step_terms: list[str]
    other_repo_name: str | None


def split_identifier(name: str) -> list[str]:
    """Split a camelCase or snake_case identifier into lowercase words."""
    parts: list[str] = []
    for chunk in re.split(r"[_\W]+", name or ""):
        if not chunk:
            continue
        pieces = _CAMEL.findall(chunk)
        if not pieces:
            pieces = [chunk]
        for piece in pieces:
            word = piece.casefold()
            if word:
                parts.append(word)
    return parts


def strip_readme_title(title: str | None) -> str:
    """Drop boilerplate prefixes from the first README heading."""
    text = (title or "").strip()
    text = re.sub(r"^#+\s*", "", text)
    changed = True
    while changed and text:
        changed = False
        lowered = text.casefold()
        for prefix in _README_PREFIXES:
            if lowered.startswith(prefix):
                text = text[len(prefix) :].strip(" :-")
                changed = True
                break
    return text


def method_name(ctx: QueryContext) -> str:
    """Up to five words from the README title, otherwise the repo name."""
    words = strip_readme_title(ctx.readme_title).split()
    if words:
        return " ".join(words[:5])
    return (ctx.repo_name or "").strip()


def anchor_terms(ctx: QueryContext) -> list[str]:
    """Lowercased unique anchors for the coarse relevance check."""
    found: list[str] = []
    seen: set[str] = set()

    def add(raw: str) -> None:
        word = raw.strip().casefold()
        if len(word) < 2 or word in seen or word in _STOPWORDS:
            return
        seen.add(word)
        found.append(word)

    repo = (ctx.repo_name or "").strip()
    if repo:
        add(repo)
        for part in split_identifier(repo):
            if len(part) >= 4:
                add(part)
    for token in re.findall(r"[A-Za-z][A-Za-z0-9.+#-]{1,}", strip_readme_title(ctx.readme_title)):
        if len(token) >= 4:
            add(token)
        for part in split_identifier(token):
            if len(part) >= 4:
                add(part)
    # step_terms are code identifiers (train, build, class); they steer search queries but are
    # far too generic to prove a paper is about this repo, so they are not anchors.
    for token in _ENGLISH.findall(ctx.goal or ""):
        add(token)
    return found


def build_queries(ctx: QueryContext, max_queries: int = 6) -> list[str]:
    """Deterministic queries, in the documented order, capped."""
    method = method_name(ctx)
    queries: list[str] = []
    if method:
        queries.append(f'"{method}"')
        queries.append(f"{method} survey")
        queries.append(f"{method} benchmark")
    other = (ctx.other_repo_name or "").strip()
    if method and other:
        queries.append(f"{method} {other} comparison")
    steps = [term.strip() for term in ctx.step_terms if term and term.strip()][:3]
    if steps:
        queries.append(" ".join(steps))
    unique: list[str] = []
    seen: set[str] = set()
    for query in queries:
        key = query.casefold()
        if key in seen:
            continue
        seen.add(key)
        unique.append(query)
    if max_queries < 0:
        max_queries = 0
    return unique[:max_queries]


def _load_prompt() -> str:
    return _PROMPT_PATH.read_text(encoding="utf-8")


def _clean_fill(raw: object) -> list[str]:
    if not isinstance(raw, list):
        return []
    cleaned: list[str] = []
    for item in raw:
        if not isinstance(item, str):
            continue
        query = sanitize_fill_in_query(item).strip()
        if len(query) > _MAX_QUERY_CHARS:
            query = query[:_MAX_QUERY_CHARS].rstrip()
        if query:
            cleaned.append(query)
        if len(cleaned) >= _MAX_FILL:
            break
    return cleaned


async def fill_queries(gateway, ctx: QueryContext, budget: CallBudget, *, settings=None) -> list[str]:
    """One strict JSON call. Empty when the scout is off, the budget is spent, or parsing fails."""
    if settings is None:
        from mo_api.config import get_settings

        settings = get_settings()
    if not getattr(settings, "paper_scout", False):
        return []
    if not budget.take():
        return []
    payload = {
        "repo": ctx.repo_name,
        "readme_title": strip_readme_title(ctx.readme_title),
        "goal": ctx.goal,
        "step_terms": list(ctx.step_terms[:8]),
        "other_repo": ctx.other_repo_name,
        "already": build_queries(ctx),
    }
    messages = [
        {"role": "system", "content": _load_prompt()},
        {"role": "user", "content": json.dumps(payload, ensure_ascii=False)},
    ]
    try:
        reply = await gateway.complete_recipe_structured(
            "paper.query_fill",
            messages,
            tool_name="query_fill",
            schema=QUERY_FILL_SCHEMA,
        )
        text = reply.text if hasattr(reply, "text") else str(reply)
        data = json.loads(text)
    except (TypeError, ValueError, AttributeError, json.JSONDecodeError):
        logger.info("paper query fill failed")
        return []
    except Exception:
        logger.info("paper query fill failed")
        return []
    if not isinstance(data, dict):
        return []
    return _clean_fill(data.get("queries"))

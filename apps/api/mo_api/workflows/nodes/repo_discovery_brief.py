"""RepoDiscovery 点名抽取与 DiscoveryBrief LLM（PRD F-015）。

正则抽取用户文本中的 GitHub URL / owner/repo；一次 JSON 调用产出意图、召回与补漏查询。
失败（配置、调用、JSON、校验）返回 None，由编排层降级。不访问 GitHub。
"""

from __future__ import annotations

import json
import re

from pydantic import ValidationError

from ...adapters.model_gateway.gateway import ModelCallError, ModelGateway
from ...adapters.model_gateway.profiles import ModelConfigError
from ...models.repo_discovery import DiscoveryBrief

_OWNER = r"[A-Za-z0-9][A-Za-z0-9._-]*"
_REPO = r"[A-Za-z0-9][A-Za-z0-9._-]*"

_GITHUB_URL_RE = re.compile(
    rf"https://github\.com/({_OWNER})/({_REPO})(?:/[^\s]*)?",
    re.IGNORECASE,
)
_SLASH_TOKEN_RE = re.compile(
    rf"(?<![A-Za-z0-9._-])({_OWNER})/({_REPO})(?![A-Za-z0-9._-])"
)
_QUALIFIER_RE = re.compile(
    r"\b(?:stars|fork|archived|org|user):\S*",
    re.IGNORECASE,
)

DISCOVERY_LLM_PROFILE_ID = "deepseek-flash"

_DISCOVERY_BRIEF_PROMPT = """You help a research assistant pick GitHub software projects.
Return ONLY JSON with keys:
  intent: named_repo | framework_comparison | algorithm_survey | tooling | other
  domain: short English domain label
  named_in_user_text: GitHub owner/repo or brand names the user already mentioned
  recalled: up to 8 well-known open-source projects a researcher would actually open
            for this goal. Each item: {brand_name, owner_repo or null, reason, confidence}
            confidence is high or medium. Do NOT invent owner_repo if unsure — use null.
            Prefer canonical upstream repos, not tutorials, awesome-lists, or homework.
  fill_in_queries: 2 or 3 short English GitHub keyword queries to find projects you
            did not recall. No qualifiers (no stars:, fork:, org:). No awesome/tutorial/homework.
Research goal: {goal}"""


def _strip_code_fence(text: str) -> str:
    text = text.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    return text.strip()


def _normalize_owner_repo(owner: str, repo: str) -> str:
    return f"{owner}/{repo.removesuffix('.git')}"


def extract_named_repos(text: str) -> list[str]:
    """从文本抽取规范化 owner/repo，保留 GitHub 原样大小写，去掉 .git 与子路径。"""
    if not text:
        return []

    found: list[str] = []
    occupied: list[tuple[int, int]] = []
    for match in _GITHUB_URL_RE.finditer(text):
        found.append(_normalize_owner_repo(match.group(1), match.group(2)))
        occupied.append(match.span())

    def _overlaps(span: tuple[int, int]) -> bool:
        start, end = span
        return any(start < occupied_end and end > occupied_start for occupied_start, occupied_end in occupied)

    for match in _SLASH_TOKEN_RE.finditer(text):
        if _overlaps(match.span()):
            continue
        found.append(_normalize_owner_repo(match.group(1), match.group(2)))

    seen: set[str] = set()
    unique: list[str] = []
    for name in found:
        if name not in seen:
            seen.add(name)
            unique.append(name)
    return unique


def select_discovery_profile(gateway: ModelGateway):
    """发现拍固定走 Flash + json，不走 reasoning profile。"""
    return gateway.select(profile_id=DISCOVERY_LLM_PROFILE_ID, need_json=True)


async def complete_discovery_json(
    gateway: ModelGateway,
    profile,
    messages: list[dict],
    *,
    max_tokens: int = 2048,
) -> str:
    """发现用的 JSON 补全：关 thinking，effort=none。"""
    return await gateway.complete(
        profile,
        messages,
        json_mode=True,
        max_tokens=max_tokens,
        thinking={"type": "disabled"},
        reasoning_effort="none",
    )


def sanitize_fill_in_query(q: str) -> str:
    """去掉 GitHub 搜索限定符片段（stars/fork/archived/org/user）。"""
    cleaned = _QUALIFIER_RE.sub(" ", q)
    return " ".join(cleaned.split())


async def generate_discovery_brief(goal: str, gateway: ModelGateway) -> DiscoveryBrief | None:
    """一次 JSON 调用生成 DiscoveryBrief；失败或校验失败返回 None。"""
    prompt = _DISCOVERY_BRIEF_PROMPT.replace("{goal}", goal)
    try:
        profile = select_discovery_profile(gateway)
        raw = await complete_discovery_json(
            gateway,
            profile,
            [{"role": "user", "content": prompt}],
        )
        data = json.loads(_strip_code_fence(raw))
        brief = DiscoveryBrief.model_validate(data)
    except (ModelConfigError, ModelCallError, ValidationError, json.JSONDecodeError):
        return None

    sanitized = [sanitize_fill_in_query(q) for q in brief.fill_in_queries]
    return brief.model_copy(update={"fill_in_queries": sanitized})

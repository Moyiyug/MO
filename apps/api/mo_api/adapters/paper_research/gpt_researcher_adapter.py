"""gpt-researcher 适配器（MO_Backend §7.4）。"""

from __future__ import annotations

import os
import re

from ...adapters.model_gateway.gateway import ModelGateway, get_model_gateway
from ...models.model import ModelProfile, ModelRole
from .base import PaperResearchError, WebResearchAdapter, WebResearchResult, WebSource


def _sanitize_error(message: str) -> str:
    text = message or "web research failed"
    text = re.sub(r"ghp_[A-Za-z0-9]+", "[REDACTED]", text)
    text = re.sub(r"(?i)(token|api[_-]?key)\s*[:=]\s*\S+", r"\1=[REDACTED]", text)
    return text[:500]


def _llm_env_value(profile: ModelProfile) -> str:
    return f"{profile.provider}:{profile.model_name}"


class GPTResearcherAdapter(WebResearchAdapter):
    def __init__(self, model_gateway: ModelGateway | None = None) -> None:
        self._gateway = model_gateway

    def _ensure_gateway(self) -> ModelGateway:
        if self._gateway is None:
            self._gateway = get_model_gateway()
        return self._gateway

    def _role_llm_env(self) -> tuple[str, str]:
        """FAST_LLM from the fast slot; SMART/STRATEGIC from thinking."""
        gateway = self._ensure_gateway()
        fast = gateway.resolve_role(ModelRole.FAST)
        thinking = gateway.resolve_role(ModelRole.THINKING)
        return _llm_env_value(fast), _llm_env_value(thinking)

    async def research(
        self,
        query: str,
        *,
        report_type: str = "research_report",
    ) -> WebResearchResult:
        try:
            from gpt_researcher import GPTResearcher
        except ImportError as exc:
            raise PaperResearchError(
                "gpt-researcher is not installed; add gpt-researcher to requirements"
            ) from exc

        # BUG-010: override gpt-researcher default openai:gpt-4.1 from role slots.
        fast_llm, thinking_llm = self._role_llm_env()
        prev_fast = os.environ.get("FAST_LLM")
        prev_smart = os.environ.get("SMART_LLM")
        prev_strategic = os.environ.get("STRATEGIC_LLM")
        os.environ["FAST_LLM"] = fast_llm
        os.environ["SMART_LLM"] = thinking_llm
        os.environ["STRATEGIC_LLM"] = thinking_llm

        try:
            researcher = GPTResearcher(query=query, report_type=report_type)
            await researcher.conduct_research()
            report = await researcher.write_report()
            source_urls = []
            if hasattr(researcher, "get_source_urls"):
                source_urls = researcher.get_source_urls() or []
        except Exception as exc:
            raise PaperResearchError(_sanitize_error(str(exc))) from exc
        finally:
            for key, prev in (
                ("FAST_LLM", prev_fast),
                ("SMART_LLM", prev_smart),
                ("STRATEGIC_LLM", prev_strategic),
            ):
                if prev is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = prev

        sources = [
            WebSource(url=str(url), summary=f"Web source: {url}")
            for url in source_urls[:20]
        ]
        sanitized_report = _sanitize_error(str(report)[:8000])
        return WebResearchResult(report=sanitized_report, sources=sources)

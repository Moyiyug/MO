"""gpt-researcher 适配器（MO_Backend §7.4）。"""

from __future__ import annotations

import asyncio
import logging
import os
import re
import sys

from langchain_core.embeddings import Embeddings

from ...adapters.model_gateway.gateway import ModelGateway, get_model_gateway
from ...models.model import ModelProfile, ModelRole
from .base import PaperResearchError, WebResearchAdapter, WebResearchResult, WebSource

logger = logging.getLogger(__name__)


def _sanitize_error(message: str) -> str:
    text = message or "web research failed"
    text = re.sub(r"ghp_[A-Za-z0-9]+", "[REDACTED]", text)
    text = re.sub(r"(?i)(token|api[_-]?key)\s*[:=]\s*\S+", r"\1=[REDACTED]", text)
    return text[:500]


def _redact(text: str) -> str:
    text = re.sub(r"ghp_[A-Za-z0-9]+", "[REDACTED]", text)
    return re.sub(r"(?i)(token|api[_-]?key)\s*[:=]\s*\S+", r"\1=[REDACTED]", text)


class _EncodingSafeStream:
    """Keep a research response when the console cannot encode the log."""

    def __init__(self, downstream) -> None:
        self._downstream = downstream
        self.failed = False

    def write(self, text) -> int:
        raw = "" if text is None else str(text)
        try:
            self._downstream.write(raw)
        except Exception:
            self.failed = True
        return len(raw)

    def flush(self) -> None:
        try:
            self._downstream.flush()
        except Exception:
            self.failed = True


def _llm_env_value(profile: ModelProfile) -> str:
    return f"{profile.provider}:{profile.model_name}"


# Env names read by the installed gpt-researcher 0.15.1 embedding constructors.
_EMBEDDING_KEY_ENV = {
    "openai": "OPENAI_API_KEY",
    "custom": "OPENAI_API_KEY",
    "azure_openai": "AZURE_OPENAI_API_KEY",
    "dashscope": "DASHSCOPE_API_KEY",
    "voyageai": "VOYAGE_API_KEY",
    "aimlapi": "AIMLAPI_API_KEY",
    "openrouter": "OPENROUTER_API_KEY",
    "minimax": "MINIMAX_API_KEY",
}
_EMBEDDING_BASE_ENV = {
    "custom": "OPENAI_BASE_URL",
    "openai": "OPENAI_BASE_URL",
    "ollama": "OLLAMA_BASE_URL",
    "azure_openai": "AZURE_OPENAI_ENDPOINT",
}
_EMBEDDING_BASE_REQUIRED = {"custom", "ollama", "azure_openai"}


def _profile_text(profile: object, name: str) -> str:
    value = getattr(profile, name, None)
    if value is None:
        return ""
    return str(value).strip()


def _profile_base_url(profile: object) -> str:
    direct = _profile_text(profile, "base_url")
    if direct:
        return direct
    env_name = _profile_text(profile, "base_url_env")
    if not env_name:
        return ""
    return os.environ.get(env_name, "").strip()


_INSTALLED_EMBEDDING_PROVIDERS: set[str] | None = None


def _load_installed_embedding_providers() -> set[str]:
    """Read the installed package's provider set, not a replaced test module."""
    import importlib.metadata
    from importlib.util import module_from_spec, spec_from_file_location
    from pathlib import Path

    try:
        dist = importlib.metadata.distribution("gpt-researcher")
        path = Path(str(dist.locate_file("gpt_researcher/memory/embeddings.py")))
    except Exception as exc:
        raise PaperResearchError("EMBEDDING_PROTOCOL_UNSUPPORTED") from exc
    if not path.is_file():
        raise PaperResearchError("EMBEDDING_PROTOCOL_UNSUPPORTED")
    spec = spec_from_file_location("_mo_installed_gpt_researcher_embeddings", path)
    if spec is None or spec.loader is None:
        raise PaperResearchError("EMBEDDING_PROTOCOL_UNSUPPORTED")
    module = module_from_spec(spec)
    try:
        spec.loader.exec_module(module)
    except Exception as exc:
        raise PaperResearchError("EMBEDDING_PROTOCOL_UNSUPPORTED") from exc
    providers = getattr(module, "_SUPPORTED_PROVIDERS", None)
    if not providers:
        raise PaperResearchError("EMBEDDING_PROTOCOL_UNSUPPORTED")
    return {str(item).strip().lower() for item in providers if str(item).strip()}


def _supported_embedding_providers() -> set[str]:
    global _INSTALLED_EMBEDDING_PROVIDERS
    if _INSTALLED_EMBEDDING_PROVIDERS is None:
        _INSTALLED_EMBEDDING_PROVIDERS = _load_installed_embedding_providers()
    return set(_INSTALLED_EMBEDDING_PROVIDERS)


def _embedding_env_updates(profile: object, supported: set[str]) -> dict[str, str]:
    """Map a role profile into gpt-researcher's EMBEDDING string.

    The provider must be one the installed package can construct. A missing
    required endpoint is a configuration error, not a silent package default.
    """
    provider = _profile_text(profile, "provider").lower()
    model = _profile_text(profile, "model_name")
    if not provider or not model or provider not in supported:
        raise PaperResearchError("EMBEDDING_PROTOCOL_UNSUPPORTED")
    updates = {"EMBEDDING": f"{provider}:{model}"}
    base = _profile_base_url(profile)
    if provider in _EMBEDDING_BASE_REQUIRED and not base:
        raise PaperResearchError("EMBEDDING_PROTOCOL_UNSUPPORTED")
    base_env = _EMBEDDING_BASE_ENV.get(provider)
    if base_env and base and (provider in _EMBEDDING_BASE_REQUIRED or provider == "openai"):
        updates[base_env] = base
    key_env = _EMBEDDING_KEY_ENV.get(provider)
    profile_key_env = _profile_text(profile, "api_key_env")
    if key_env and profile_key_env and profile_key_env != key_env:
        secret = os.environ.get(profile_key_env, "").strip()
        if secret:
            updates[key_env] = secret
    return updates


def _swap_env(updates: dict[str, str]) -> dict[str, str | None]:
    previous: dict[str, str | None] = {}
    for key, value in updates.items():
        previous[key] = os.environ.get(key)
        os.environ[key] = value
    return previous


def _restore_env(
    previous: dict[str, str | None], applied: dict[str, str] | None = None
) -> None:
    """Undo a swap, but only for variables still holding the value we put there.

    The research call runs for minutes. If the user saves a key in Settings
    meanwhile, ApiKeyStore writes the new value into os.environ; blindly
    restoring ``previous`` would put the old key back. A variable that no
    longer matches what we applied was changed by someone else, so it stays.
    """
    for key, value in previous.items():
        if applied is not None and os.environ.get(key) != applied.get(key):
            continue
        if value is None:
            os.environ.pop(key, None)
        else:
            os.environ[key] = value


# One lock for the process env and dashscope.api_key. Created on first use
# inside a running loop; asyncio.Lock() at import has no loop to bind to.
_ENV_SWAP_LOCK: asyncio.Lock | None = None


def _env_swap_lock() -> asyncio.Lock:
    global _ENV_SWAP_LOCK
    if _ENV_SWAP_LOCK is None:
        _ENV_SWAP_LOCK = asyncio.Lock()
    return _ENV_SWAP_LOCK


def _remember_dashscope_api_key() -> tuple[object, object] | None:
    module = sys.modules.get("dashscope")
    if module is None:
        return None
    return module, getattr(module, "api_key", None)


def _restore_dashscope_api_key(remembered: tuple[object, object] | None) -> None:
    current = sys.modules.get("dashscope")
    if current is None:
        return
    if remembered is not None and remembered[0] is current:
        current.api_key = remembered[1]
        return
    if remembered is None:
        current.api_key = None


def _status_code(exc: BaseException, depth: int = 0) -> int | None:
    if depth > 4:
        return None
    status = getattr(exc, "status_code", None)
    if isinstance(status, int):
        return status
    response = getattr(exc, "response", None)
    status = getattr(response, "status_code", None) if response is not None else None
    if isinstance(status, int):
        return status
    cause = exc.__cause__
    if isinstance(cause, BaseException) and cause is not exc:
        return _status_code(cause, depth + 1)
    return None


class _EmbeddingCallObserver(Embeddings):
    """Record a failure on the embedding object the installed filter calls."""

    def __init__(self, inner: object) -> None:
        self._inner = inner
        self.failed = False
        self.status_code: int | None = None

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return self._invoke("embed_documents", texts)

    def embed_query(self, text: str) -> list[float]:
        return self._invoke("embed_query", text)

    async def aembed_documents(self, texts: list[str]) -> list[list[float]]:
        return await self._ainvoke("aembed_documents", texts)

    async def aembed_query(self, text: str) -> list[float]:
        return await self._ainvoke("aembed_query", text)

    def _invoke(self, name: str, *args, **kwargs):
        method = getattr(self._inner, name)
        try:
            return method(*args, **kwargs)
        except Exception as exc:
            self._note(exc)
            raise

    async def _ainvoke(self, name: str, *args, **kwargs):
        method = getattr(self._inner, name)
        try:
            return await method(*args, **kwargs)
        except Exception as exc:
            self._note(exc)
            raise

    def _note(self, exc: BaseException) -> None:
        self.failed = True
        status = _status_code(exc)
        if isinstance(status, int):
            self.status_code = status


def _attach_embedding_observer(researcher: object) -> _EmbeddingCallObserver | None:
    memory = getattr(researcher, "memory", None)
    if memory is None:
        return None
    getter = getattr(memory, "get_embeddings", None)
    if not callable(getter):
        return None
    try:
        inner = getter()
    except Exception:
        return None
    if inner is None:
        return None
    observer = _EmbeddingCallObserver(inner)

    def _get():
        return observer

    try:
        memory.get_embeddings = _get
    except Exception:
        return None
    if getattr(memory, "_embeddings", None) is not None:
        try:
            memory._embeddings = observer
        except Exception:
            pass
    return observer


def _source_urls(researcher: object | None) -> list[str]:
    if researcher is None:
        return []
    raw: list[object] = []
    getter = getattr(researcher, "get_source_urls", None)
    if callable(getter):
        try:
            raw = list(getter() or [])
        except Exception:
            raw = []
    if not raw:
        source_getter = getattr(researcher, "get_research_sources", None)
        if callable(source_getter):
            try:
                items = source_getter() or []
            except Exception:
                items = []
            for item in items:
                if isinstance(item, dict) and item.get("url"):
                    raw.append(item["url"])
                elif isinstance(item, str):
                    raw.append(item)
    seen: list[str] = []
    for url in raw:
        text = str(url).strip()
        if text and text not in seen:
            seen.append(text)
    return seen[:20]


def _context_present(researcher: object) -> bool:
    getter = getattr(researcher, "get_research_context", None)
    if not callable(getter):
        return True
    try:
        context = getter()
    except Exception:
        return False
    if context is None:
        return False
    if isinstance(context, str):
        return bool(context.strip())
    if isinstance(context, (list, tuple, set)):
        return any(str(item).strip() for item in context)
    return bool(context)


_EXCERPT_CHARS = 1500


def _source_excerpts(researcher: object | None) -> dict[str, str]:
    """Scraped page text keyed by URL, trimmed to a citation-sized excerpt."""
    getter = getattr(researcher, "get_research_sources", None) if researcher is not None else None
    if not callable(getter):
        return {}
    try:
        items = list(getter() or [])
    except Exception:
        return {}
    excerpts: dict[str, str] = {}
    for item in items:
        if not isinstance(item, dict) or not item.get("url"):
            continue
        text = item.get("raw_content") or item.get("content") or item.get("body") or ""
        if not isinstance(text, str) or not text.strip():
            continue
        excerpts.setdefault(str(item["url"]).strip(), _excerpt(text))
    return excerpts


def _excerpt(text: str) -> str:
    """Keep paragraphs with numbers first (measured facts), then the opening, in page order."""
    paragraphs = [" ".join(part.split()) for part in re.split(r"\n\s*\n|\n", text)]
    paragraphs = [part for part in paragraphs if len(part) >= 30]
    ranked = sorted(range(len(paragraphs)), key=lambda i: (not re.search(r"\d", paragraphs[i]), i))
    chosen: list[int] = []
    used = 0
    for index in ranked:
        size = len(paragraphs[index]) + 1
        if used + size > _EXCERPT_CHARS:
            continue
        chosen.append(index)
        used += size
    return "\n".join(paragraphs[i] for i in sorted(chosen))[:_EXCERPT_CHARS]


def _web_sources(urls: list[str], researcher: object | None = None) -> list[WebSource]:
    excerpts = _source_excerpts(researcher)
    return [
        WebSource(url=url, summary=_redact(excerpts[url]) if excerpts.get(url) else f"Web source: {url}")
        for url in urls
    ]


def _encoding_notes(encoding_failed: bool) -> tuple[list[str], list[str]]:
    if not encoding_failed:
        return [], []
    return (
        ["LOG_ENCODING_FAILED"],
        ["Research log encoding failed; the returned research was kept."],
    )


def _embedding_failure_result(urls: list[str], *, encoding_failed: bool) -> WebResearchResult:
    extra_codes, extra_diagnostics = _encoding_notes(encoding_failed)
    if not urls:
        return WebResearchResult(
            report="",
            sources=[],
            fetched_pages=0,
            status="failed",
            diagnostic_codes=["EMBEDDING_REQUEST_FAILED", *extra_codes],
            diagnostics=[
                "Embedding request failed before any source was returned.",
                *extra_diagnostics,
            ],
        )
    return WebResearchResult(
        report="",
        sources=_web_sources(urls),
        fetched_pages=len(urls),
        status="partial",
        diagnostic_codes=["EMBEDDING_REQUEST_FAILED", *extra_codes],
        diagnostics=[
            "Embedding request failed after sources were returned.",
            *extra_diagnostics,
        ],
    )


def _unverified_context_result(urls: list[str], *, encoding_failed: bool) -> WebResearchResult:
    extra_codes, extra_diagnostics = _encoding_notes(encoding_failed)
    return WebResearchResult(
        report="",
        sources=_web_sources(urls),
        fetched_pages=len(urls),
        status="partial",
        diagnostic_codes=["WEB_RESEARCH_CONTEXT_UNVERIFIED", *extra_codes],
        diagnostics=[
            "Sources were returned, but the research context was not verified.",
            *extra_diagnostics,
        ],
    )


def _failed_gap_result(*, encoding_failed: bool) -> WebResearchResult:
    extra_codes, extra_diagnostics = _encoding_notes(encoding_failed)
    return WebResearchResult(
        report="",
        sources=[],
        fetched_pages=0,
        status="failed",
        diagnostic_codes=["WEB_RESEARCH_GAP", *extra_codes],
        diagnostics=["No citable source was returned.", *extra_diagnostics],
    )


async def _conduct_research(query: str, report_type: str) -> WebResearchResult:
    """Run gpt-researcher with the current process environment. Never edits os.environ."""
    from gpt_researcher import GPTResearcher

    dashscope_api_key = _remember_dashscope_api_key()
    previous_stdout = sys.stdout
    safe_stdout = _EncodingSafeStream(previous_stdout)
    sys.stdout = safe_stdout
    researcher = None
    observer: _EmbeddingCallObserver | None = None
    try:
        try:
            researcher = GPTResearcher(query=query, report_type=report_type)
            observer = _attach_embedding_observer(researcher)
            await researcher.conduct_research()
            urls = _source_urls(researcher)
            if observer is not None and observer.failed:
                return _embedding_failure_result(
                    urls, encoding_failed=safe_stdout.failed
                )
            if not urls or not _context_present(researcher):
                if urls and not _context_present(researcher):
                    return _unverified_context_result(
                        urls, encoding_failed=safe_stdout.failed
                    )
                return _failed_gap_result(encoding_failed=safe_stdout.failed)
            report = await researcher.write_report()
            if safe_stdout.failed:
                safe_stdout.write("research log encoding failed; response kept\n")
        except PaperResearchError:
            raise
        except Exception as exc:
            urls = _source_urls(researcher)
            if observer is not None and observer.failed:
                return _embedding_failure_result(
                    urls, encoding_failed=safe_stdout.failed
                )
            raise PaperResearchError(_sanitize_error(str(exc))) from exc
        finally:
            sys.stdout = previous_stdout
    finally:
        _restore_dashscope_api_key(dashscope_api_key)
    codes = ["LOG_ENCODING_FAILED"] if safe_stdout.failed else []
    return WebResearchResult(
        report=_sanitize_error(str(report)[:8000]),
        sources=_web_sources(urls, researcher),
        fetched_pages=len(urls),
        status="complete",
        diagnostic_codes=codes,
        diagnostics=(
            ["Research log encoding failed; the returned research was kept."]
            if safe_stdout.failed
            else []
        ),
    )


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

    def _embedding_profile(self) -> object:
        try:
            return self._ensure_gateway().resolve_role(ModelRole.EMBEDDING)
        except PaperResearchError:
            raise
        except Exception as exc:
            raise PaperResearchError("EMBEDDING_PROFILE_UNAVAILABLE") from exc

    async def research(
        self,
        query: str,
        *,
        report_type: str = "research_report",
    ) -> WebResearchResult:
        try:
            import gpt_researcher  # noqa: F401
        except ImportError as exc:
            raise PaperResearchError(
                "gpt-researcher is not installed; add gpt-researcher to requirements"
            ) from exc
        from ...config import get_settings

        updates = self._env_updates()
        if bool(getattr(get_settings(), "web_research_isolated_worker", False)):
            from .research_worker_client import ResearchWorkerClient

            client = ResearchWorkerClient(
                timeout_seconds=float(
                    getattr(get_settings(), "web_research_worker_timeout_seconds", 900)
                )
            )
            return await client.run(query, report_type, updates)
        async with _env_swap_lock():
            previous_env = _swap_env(updates)
            try:
                return await _conduct_research(query, report_type)
            finally:
                _restore_env(previous_env, updates)

    def _env_updates(self) -> dict[str, str]:
        # Role slots override the package defaults. The embedding provider has
        # to be one this install can construct; otherwise do not call.
        fast_llm, thinking_llm = self._role_llm_env()
        supported = _supported_embedding_providers()
        embedding_updates = _embedding_env_updates(self._embedding_profile(), supported)
        from ...config import get_settings

        settings = get_settings()
        extra_env: dict[str, str] = {}
        retriever = getattr(settings, "web_search_retriever", "")
        if retriever:
            extra_env["RETRIEVER"] = retriever
        if getattr(settings, "web_research_allow_private_urls", False):
            extra_env["ALLOW_PRIVATE_URLS"] = "true"
        from ...services import network_config

        # Settings → 网络: proxy + fake-ip trust for the web-research child (env restored after).
        extra_env.update(network_config.research_env_updates())
        logger.info("web research retriever: %s", retriever or "upstream-default")
        return {
            "FAST_LLM": fast_llm,
            "SMART_LLM": thinking_llm,
            "STRATEGIC_LLM": thinking_llm,
            **embedding_updates,
            **extra_env,
        }

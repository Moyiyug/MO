"""Provider prompt-cache telemetry (DeepSeek context caching).

DeepSeek caches request prefixes automatically and reports ``prompt_cache_hit_tokens`` /
``prompt_cache_miss_tokens`` in ``usage``; a hit needs a byte-identical prefix that ends on a
persisted cache unit (end of a previous request's input or output, a detected common prefix,
or a fixed interval). dsh treats per-step cache-read tokens as *the* production signal for
prefix stability (agent-loop ``request-cache.e2e.ts``); this module is MO's equivalent.

Opt-in, local only, never content of keys:

- ``MO_CACHE_LOG=<path.jsonl>``: one line per provider response with the call site (recipe id),
  token counts and a structural fingerprint of the request (per-message hashes), so
  consecutive requests of one call site can be diffed without storing prompts.
- ``MO_PROMPT_TRACE=<dir>``: additionally dump the request (messages + tools, no api key) as
  JSON for offline prefix diffing. Debug only; prompts stay on this machine.
"""

from __future__ import annotations

import hashlib
import json
import os
import threading
import time
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any, Iterator

_call_site: ContextVar[str | None] = ContextVar("mo_call_site", default=None)
_lock = threading.Lock()
_seq = 0

_REQUEST_KEYS = (
    "model",
    "messages",
    "tools",
    "tool_choice",
    "response_format",
    "extra_body",
    "reasoning_effort",
    "temperature",
)


@contextmanager
def call_site(label: str) -> Iterator[None]:
    """Label provider calls made in this scope (child tasks inherit the label)."""
    token = _call_site.set(label)
    try:
        yield
    finally:
        _call_site.reset(token)


def current_call_site() -> str | None:
    return _call_site.get()


def _field(value: Any, name: str) -> Any:
    return value.get(name) if isinstance(value, dict) else getattr(value, name, None)


def _int(value: Any) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else None


def cache_usage(response: Any) -> dict[str, int]:
    """prompt/completion tokens plus DeepSeek's cache split (OpenAI ``cached_tokens`` fallback)."""
    usage = _field(response, "usage")
    if usage is None:
        return {}
    out: dict[str, int] = {}
    for key in ("prompt_tokens", "completion_tokens", "prompt_cache_hit_tokens", "prompt_cache_miss_tokens"):
        raw = _int(_field(usage, key))
        if raw is not None:
            out[key] = raw
    if "prompt_cache_hit_tokens" not in out:
        details = _field(usage, "prompt_tokens_details")
        cached = _int(_field(details, "cached_tokens")) if details is not None else None
        if cached is not None:
            out["prompt_cache_hit_tokens"] = cached
            if "prompt_tokens" in out:
                out["prompt_cache_miss_tokens"] = max(0, out["prompt_tokens"] - cached)
    return out


def _digest(value: Any) -> str:
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, sort_keys=False, default=str)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:12]


def fingerprint(kwargs: dict[str, Any]) -> dict[str, Any]:
    """Order-preserving structural hashes: the header (tools + call config) and each message."""
    header = {k: kwargs.get(k) for k in _REQUEST_KEYS if k != "messages" and k in kwargs}
    messages = kwargs.get("messages") or []
    return {
        "header": _digest(header),
        "tools": _digest(kwargs.get("tools") or []),
        "n_tools": len(kwargs.get("tools") or []),
        "messages": [
            f"{m.get('role', '?')}:{_digest(m)}" if isinstance(m, dict) else f"?:{_digest(m)}"
            for m in messages
        ],
    }


def record(kwargs: dict[str, Any], response: Any, *, elapsed_s: float | None = None, site: str | None = None) -> None:
    log_path = os.environ.get("MO_CACHE_LOG")
    trace_dir = os.environ.get("MO_PROMPT_TRACE")
    if not log_path and not trace_dir:
        return
    global _seq
    try:
        label = site or _call_site.get() or "direct"
        with _lock:
            _seq += 1
            seq = _seq
        entry: dict[str, Any] = {
            "ts": round(time.time(), 3),
            "seq": seq,
            "pid": os.getpid(),
            "site": label,
            "model": kwargs.get("model"),
            **cache_usage(response),
            "fp": fingerprint(kwargs),
        }
        if elapsed_s is not None:
            entry["elapsed_s"] = round(elapsed_s, 2)
        if trace_dir:
            os.makedirs(trace_dir, exist_ok=True)
            name = f"{os.getpid()}-{seq:06d}-{label.replace('/', '_')}.json"
            request = {k: kwargs[k] for k in _REQUEST_KEYS if k in kwargs}
            with open(os.path.join(trace_dir, name), "w", encoding="utf-8") as handle:
                json.dump({"site": label, "usage": cache_usage(response), "request": request}, handle, ensure_ascii=False, default=str)
            entry["trace"] = name
        if log_path:
            with _lock, open(log_path, "a", encoding="utf-8") as handle:
                handle.write(json.dumps(entry, ensure_ascii=False) + "\n")
    except Exception:  # noqa: BLE001 - telemetry must never break a model call
        return


_litellm_hooked = False


def install_litellm_callback() -> None:
    """Record calls that bypass the gateway (PaperQA's own LiteLLM router) under a ``paperqa*``
    call site. Gateway calls are recorded by the gateway itself and skipped here."""
    global _litellm_hooked
    if _litellm_hooked or not (os.environ.get("MO_CACHE_LOG") or os.environ.get("MO_PROMPT_TRACE")):
        return
    try:
        import litellm
        from litellm.integrations.custom_logger import CustomLogger
    except Exception:  # noqa: BLE001
        return

    class _CacheLogger(CustomLogger):  # type: ignore[misc]
        async def async_log_success_event(self, kwargs, response_obj, start_time, end_time):  # noqa: ANN001
            site = _call_site.get()
            if not site or not site.startswith("paperqa"):
                return
            if not isinstance(kwargs, dict) or "messages" not in kwargs:
                return  # embeddings
            try:
                elapsed = (end_time - start_time).total_seconds()
            except Exception:  # noqa: BLE001
                elapsed = None
            record(kwargs, response_obj, elapsed_s=elapsed, site=site)

    litellm.callbacks = [*(litellm.callbacks or []), _CacheLogger()]
    _litellm_hooked = True

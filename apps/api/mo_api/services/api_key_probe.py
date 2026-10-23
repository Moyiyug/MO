""""测试连接" for a provider key: one tiny real call, a fixed-copy verdict.

Provider error text is never returned (some providers echo part of the key);
the verdict reuses the gateway's account-error classification (d1bbb2e).
"""

from __future__ import annotations

import logging
import os
import time
from typing import Literal

import httpx

from ..adapters.model_gateway.gateway import (
    ModelCallError,
    ModelConfigError,
    ModelGateway,
    _account_failure_code,
    account_error_code,
)
from ..adapters.model_gateway.profiles import ProfileStore
from ..models.model import ModelRole
from .api_key_store import ApiKeyStore, provider

logger = logging.getLogger("mo_api.api_keys")

ProbeStatus = Literal["ok", "quota", "auth", "rate_limited", "not_configured", "unsupported", "network", "error"]

MESSAGES: dict[str, str] = {
    "ok": "连接成功，Key 可以正常使用。",
    "quota": "余额不足：Key 有效，但账户余额不足，请到服务商控制台充值后重试。",
    "auth": "Key 无效：服务商拒绝了这个 Key，请检查是否复制完整、是否已被删除或停用。",
    "not_configured": "还没有配置这个服务商的 Key。",
    "unsupported": "这个服务商暂不支持测试连接，保存后在实际使用时生效。",
    "rate_limited": "请求太频繁：服务商暂时限流了这次测试，Key 本身没有被拒绝，请稍后再试。",
    "network": "连接失败：暂时连不上服务商，请检查网络后重试。",
    "error": "测试失败：服务商返回了错误，请稍后重试。",
}

_CODE_TO_STATUS = {"MODEL_QUOTA_EXHAUSTED": "quota", "MODEL_AUTH_FAILED": "auth"}


def _result(status: str, started: float | None = None) -> dict[str, object]:
    latency = int((time.perf_counter() - started) * 1000) if started is not None else None
    return {"ok": status == "ok", "status": status, "message": MESSAGES[status], "latency_ms": latency}


def _profile_for_env(store: ProfileStore, gateway: ModelGateway, env_var: str):
    try:
        fast = gateway.resolve_role(ModelRole.FAST)
        if fast.api_key_env == env_var:
            return fast
    except ModelConfigError:
        pass
    for profile in store.all():
        caps = profile.capabilities
        if profile.api_key_env == env_var and getattr(caps, "text", False):
            return profile
    return None


async def _probe_chat(store: ProfileStore, gateway: ModelGateway, env_var: str) -> str:
    profile = _profile_for_env(store, gateway, env_var)
    if profile is None:
        return "unsupported"
    try:
        await gateway.ping_profile(profile)
        return "ok"
    except ModelConfigError:
        return "not_configured"
    except ModelCallError as exc:
        code = account_error_code(exc) or getattr(exc, "code", None)
        if code in _CODE_TO_STATUS:
            return _CODE_TO_STATUS[code]
        if code == "MODEL_TIMEOUT":
            return "network"
        return "error"


async def _probe_qwen(key: str, client: httpx.AsyncClient | None = None) -> str:
    from ..adapters.embeddings.qwen_text_embedding import (
        DEFAULT_MODEL,
        compatible_base_url,
    )

    url = compatible_base_url(os.environ.get("QWEN_BASE_URL")) + "/embeddings"
    payload = {"model": DEFAULT_MODEL, "input": ["ping"], "dimensions": 64, "encoding_format": "float"}
    own = client is None
    http = client or httpx.AsyncClient(timeout=httpx.Timeout(15.0, connect=8.0))
    try:
        response = await http.post(url, json=payload, headers={"Authorization": f"Bearer {key}"})
    except httpx.HTTPError:
        return "network"
    finally:
        if own:
            await http.aclose()
    if response.status_code == 200:
        return "ok"
    text = (response.text or "")[:2000].casefold()
    if response.status_code in (400, 401, 403) and ("arrearage" in text or "quota" in text):
        return "quota"

    class _Http(Exception):
        def __init__(self, status: int, body: str) -> None:
            super().__init__(body)
            self.status_code = status

    code = _account_failure_code(_Http(response.status_code, text))
    if code in _CODE_TO_STATUS:
        return _CODE_TO_STATUS[code]
    if response.status_code == 400 and ("api key" in text or "apikey" in text):
        return "auth"
    return "error"


async def _probe_http(
    url: str,
    *,
    headers: dict[str, str] | None = None,
    params: dict[str, str] | None = None,
    client: httpx.AsyncClient | None = None,
) -> str:
    """One GET; status code -> verdict. The response body is never returned."""
    from .network_config import httpx_kwargs

    own = client is None
    http = client or httpx.AsyncClient(**httpx_kwargs(timeout=httpx.Timeout(15.0, connect=8.0)))
    try:
        response = await http.get(url, headers=headers or {}, params=params or {})
    except httpx.HTTPError:
        return "network"
    finally:
        if own:
            await http.aclose()
    code = response.status_code
    if code == 200:
        return "ok"
    if code == 429:
        return "rate_limited"
    if code in (401, 403):
        # GitHub answers 403 for an exhausted rate limit too (header says remaining=0)
        if response.headers.get("x-ratelimit-remaining") == "0":
            return "rate_limited"
        return "auth"
    if code == 400:
        return "auth"
    return "error"


async def _probe_github(key: str, client: httpx.AsyncClient | None = None) -> str:
    from ..config import get_settings

    base = (get_settings().github_api_base_url or "https://api.github.com").rstrip("/")
    return await _probe_http(
        f"{base}/rate_limit",
        headers={
            "Authorization": f"Bearer {key}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        },
        client=client,
    )


async def _probe_semantic_scholar(key: str, client: httpx.AsyncClient | None = None) -> str:
    return await _probe_http(
        "https://api.semanticscholar.org/graph/v1/paper/search",
        headers={"x-api-key": key},
        params={"query": "attention", "limit": "1", "fields": "title"},
        client=client,
    )


async def _probe_openalex(key: str, client: httpx.AsyncClient | None = None) -> str:
    return await _probe_http(
        "https://api.openalex.org/works",
        params={"search": "attention", "per_page": "1", "select": "id", "api_key": key},
        client=client,
    )


_HTTP_PROBES = {
    "github": _probe_github,
    "semantic_scholar": _probe_semantic_scholar,
    "openalex": _probe_openalex,
}


async def probe_provider(
    provider_id: str,
    keys: ApiKeyStore,
    store: ProfileStore,
    gateway: ModelGateway,
) -> dict[str, object]:
    item = provider(provider_id)
    if not item.testable:
        return _result("unsupported")
    key = keys.effective_key(item.id)
    if not key:
        return _result("not_configured")
    started = time.perf_counter()
    try:
        if item.id == "qwen":
            status = await _probe_qwen(key)
        elif item.id in _HTTP_PROBES:
            status = await _HTTP_PROBES[item.id](key)
        else:
            status = await _probe_chat(store, gateway, item.env_var)
    except Exception:  # noqa: BLE001 - never surface provider text
        logger.warning("api key probe failed unexpectedly for provider=%s", item.id)
        status = "error"
    logger.info("api key probe provider=%s status=%s", item.id, status)
    return _result(status, started)

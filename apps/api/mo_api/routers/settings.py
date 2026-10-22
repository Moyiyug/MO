"""Settings → API 密钥：save / clear / test provider keys (local only).

Keys are write-only from the browser's point of view: responses carry
configured / source / last four characters, never the key.
"""

from __future__ import annotations

import re

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel

from ..adapters.model_gateway.gateway import ModelGateway, get_model_gateway
from ..adapters.model_gateway.profiles import ProfileStore, get_profile_store
from ..config import get_settings
from ..services.api_key_probe import probe_provider
from ..services.api_key_store import ApiKeyError, ApiKeyStore, get_api_key_store

router = APIRouter(prefix="/api/settings/api-keys", tags=["settings"])

_LOOPBACK = {"127.0.0.1", "::1", "localhost", "testclient"}


def _origin_allowed(origin: str) -> bool:
    settings = get_settings()
    if origin in settings.cors_origins_list:
        return True
    pattern = settings.cors_allow_origin_regex
    return bool(pattern and re.fullmatch(pattern, origin))


def require_local(request: Request) -> None:
    """Key endpoints answer only loopback clients from an allowed (local) origin."""
    host = request.client.host if request.client else ""
    if host not in _LOOPBACK:
        raise HTTPException(status.HTTP_403_FORBIDDEN, detail="API Key 只能在本机上配置。")
    origin = request.headers.get("origin")
    if origin and not _origin_allowed(origin):
        raise HTTPException(status.HTTP_403_FORBIDDEN, detail="不允许从这个来源修改 API Key。")
    if request.method in {"PUT", "POST", "PATCH"}:
        content_type = request.headers.get("content-type", "")
        if not content_type.split(";")[0].strip().lower() == "application/json":
            raise HTTPException(status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, detail="请求格式不正确。")


class ApiKeyStatus(BaseModel):
    provider: str
    label: str
    purpose: str
    required: bool
    testable: bool
    console_url: str
    configured: bool
    source: str
    masked: str | None
    updated_at: str | None
    env_fallback: bool


class ApiKeyList(BaseModel):
    providers: list[ApiKeyStatus]


class ApiKeyTestResult(BaseModel):
    ok: bool
    status: str
    message: str
    latency_ms: int | None


def _fail(exc: ApiKeyError) -> HTTPException:
    return HTTPException(status_code=exc.status_code, detail=exc.message)


@router.get("", response_model=ApiKeyList, dependencies=[Depends(require_local)])
def list_api_keys(keys: ApiKeyStore = Depends(get_api_key_store)) -> ApiKeyList:
    return ApiKeyList(providers=[ApiKeyStatus(**s) for s in keys.statuses()])


@router.put("/{provider_id}", response_model=ApiKeyStatus, dependencies=[Depends(require_local)])
async def save_api_key(
    provider_id: str,
    request: Request,
    keys: ApiKeyStore = Depends(get_api_key_store),
) -> ApiKeyStatus:
    # Parsed by hand: FastAPI's 422 body echoes the submitted input, which here is a secret.
    try:
        body = await request.json()
    except Exception:  # noqa: BLE001
        body = None
    raw = body.get("api_key") if isinstance(body, dict) else None
    if not isinstance(raw, str):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail="请求格式不正确：缺少 api_key。")
    try:
        keys.set(provider_id, raw)
        return ApiKeyStatus(**keys.status(provider_id))
    except ApiKeyError as exc:
        raise _fail(exc) from None


@router.delete("/{provider_id}", response_model=ApiKeyStatus, dependencies=[Depends(require_local)])
def clear_api_key(
    provider_id: str,
    keys: ApiKeyStore = Depends(get_api_key_store),
) -> ApiKeyStatus:
    try:
        keys.clear(provider_id)
        return ApiKeyStatus(**keys.status(provider_id))
    except ApiKeyError as exc:
        raise _fail(exc) from None


@router.post("/{provider_id}/test", response_model=ApiKeyTestResult, dependencies=[Depends(require_local)])
async def test_api_key(
    provider_id: str,
    keys: ApiKeyStore = Depends(get_api_key_store),
    store: ProfileStore = Depends(get_profile_store),
    gateway: ModelGateway = Depends(get_model_gateway),
) -> ApiKeyTestResult:
    try:
        return ApiKeyTestResult(**await probe_provider(provider_id, keys, store, gateway))
    except ApiKeyError as exc:
        raise _fail(exc) from None

"""Settings → 网络：outbound proxy / fake-ip preferences and connectivity checks (local only)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from ..services import network_config
from .settings import require_local

router = APIRouter(prefix="/api/settings/network", tags=["settings"], dependencies=[Depends(require_local)])


class NetworkSettingsBody(BaseModel):
    mode: str
    proxy_url: str = ""
    trust_fake_ip: bool | None = None
    fake_ip_ranges: str | None = None


def _save(body: NetworkSettingsBody) -> dict[str, Any] | JSONResponse:
    proxy_url = body.proxy_url
    if "***@" in proxy_url:  # redacted echo from the page: keep the stored credentials
        proxy_url = network_config.current().proxy_url
    try:
        prefs = network_config.save(body.mode, proxy_url, body.trust_fake_ip, body.fake_ip_ranges)
    except network_config.NetworkConfigError as exc:
        return JSONResponse(status_code=422, content={"error": exc.code, "detail": exc.message})
    return network_config.public(prefs)


@router.get("")
def read_network_settings() -> dict[str, Any]:
    return network_config.public()


@router.put("")
def put_network_settings(body: NetworkSettingsBody):
    return _save(body)


@router.post("/detect")
async def detect_network() -> dict[str, Any]:
    return await network_config.detect()


@router.post("/apply-recommended")
async def apply_recommended():
    report = await network_config.detect()
    rec = report["recommendation"]
    saved = _save(NetworkSettingsBody(mode=rec["mode"], proxy_url=rec["proxy_url"], trust_fake_ip=rec["trust_fake_ip"]))
    if isinstance(saved, JSONResponse):
        return saved
    after = await network_config.detect()
    return {"settings": saved, "recommendation": rec, "report": after}

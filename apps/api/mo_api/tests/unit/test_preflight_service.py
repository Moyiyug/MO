"""PreflightService 单元测试（F-005 / F-012）。

测试执行前检查逻辑：
- check_required_model_profiles: thinking + fast 角色名片与 API 密钥
- check_git_available: git 可用性检查
"""

from __future__ import annotations

import json
import types
from pathlib import Path

import pytest

from mo_api.adapters.model_gateway.gateway import ModelGateway
from mo_api.adapters.model_gateway.profiles import ProfileStore, load_profiles
from mo_api.services.preflight_service import PreflightService

_FLASH_ROLES = {
    "thinking": "deepseek-flash",
    "fast": "deepseek-flash",
    "vision": "kimi-vision",
    "embedding": "kimi-vision",
}


def _write_profiles(tmp_path: Path) -> Path:
    config = {
        "profiles": [
            {
                "id": "deepseek-flash",
                "provider": "deepseek",
                "model_name": "deepseek-flash",
                "api_key_env": "DEEPSEEK_API_KEY",
                "capabilities": {"text": True, "json_mode": True},
            },
            {
                "id": "deepseek-reasoning",
                "provider": "deepseek",
                "model_name": "deepseek-v4-pro",
                "api_key_env": "DEEPSEEK_API_KEY",
                "capabilities": {"text": True, "reasoning": True, "json_mode": True},
            },
            {
                "id": "fast-alt",
                "provider": "deepseek",
                "model_name": "deepseek-flash",
                "api_key_env": "FAST_MODEL_API_KEY",
                "capabilities": {"text": True, "json_mode": True},
            },
            {
                "id": "kimi-vision",
                "provider": "moonshot",
                "model_name": "kimi-k2.6",
                "api_key_env": "KIMI_API_KEY",
                "capabilities": {"text": True, "vision": True},
            },
        ],
    }
    path = tmp_path / "model_profiles.json"
    path.write_text(json.dumps(config), encoding="utf-8")
    return path


def _service(tmp_path: Path, roles: dict[str, str]) -> tuple[PreflightService, ModelGateway]:
    store = ProfileStore(load_profiles(_write_profiles(tmp_path)), roles=roles)
    gateway = ModelGateway(store)

    def _boom_select(**_kwargs):
        raise AssertionError("preflight must not call select()")

    gateway.select = _boom_select  # type: ignore[method-assign]
    return PreflightService(gateway, store), gateway


# ── Tests: check_required_model_profiles ──────────────────────────────────

class TestCheckRequiredModelProfiles:
    def test_shared_deepseek_key_passes_both_flash_slots(self, tmp_path, monkeypatch):
        monkeypatch.setenv("DEEPSEEK_API_KEY", "shared-key")
        monkeypatch.delenv("KIMI_API_KEY", raising=False)
        svc, _gw = _service(tmp_path, _FLASH_ROLES)

        errors = svc.check_required_model_profiles()

        assert errors == []

    def test_missing_fast_key_includes_env_name(self, tmp_path, monkeypatch):
        monkeypatch.setenv("DEEPSEEK_API_KEY", "think-key")
        monkeypatch.delenv("FAST_MODEL_API_KEY", raising=False)
        monkeypatch.delenv("KIMI_API_KEY", raising=False)
        svc, _gw = _service(
            tmp_path,
            {
                "thinking": "deepseek-reasoning",
                "fast": "fast-alt",
                "vision": "kimi-vision",
                "embedding": "kimi-vision",
            },
        )

        errors = svc.check_required_model_profiles()

        assert errors
        assert any("FAST_MODEL_API_KEY" in item for item in errors)
        assert not any("KIMI_API_KEY" in item for item in errors)

    def test_unknown_fast_role_does_not_fallback(self, tmp_path, monkeypatch):
        monkeypatch.setenv("DEEPSEEK_API_KEY", "think-key")
        svc, _gw = _service(
            tmp_path,
            {
                "thinking": "deepseek-flash",
                "fast": "does-not-exist",
                "vision": "kimi-vision",
                "embedding": "kimi-vision",
            },
        )

        errors = svc.check_required_model_profiles()

        assert len(errors) == 1
        assert "fast" in errors[0]
        assert "does-not-exist" in errors[0]

    def test_vision_and_embedding_keys_are_not_hard_gates(self, tmp_path, monkeypatch):
        monkeypatch.setenv("DEEPSEEK_API_KEY", "shared-key")
        monkeypatch.delenv("KIMI_API_KEY", raising=False)
        svc, _gw = _service(tmp_path, _FLASH_ROLES)

        errors = svc.check_required_model_profiles()

        assert errors == []
        assert not any("KIMI_API_KEY" in item for item in errors)


# ── Tests: check_git_available ────────────────────────────────────────────

@pytest.mark.asyncio
class TestCheckGitAvailable:
    """测试 check_git_available() 的三种路径。

    使用 monkeypatch 替换 subprocess.run 避免真实创建子进程；
    同时 mock shutil.which 控制 git 路径查找。
    """

    async def test_git_available_success(self, monkeypatch):
        """git --version 退出码 0 → 返回 None。"""
        import subprocess

        svc = PreflightService(gateway=None, store=None)
        monkeypatch.setattr("shutil.which", lambda _: "/usr/bin/git")
        monkeypatch.setattr(
            "subprocess.run",
            lambda *a, **kw: subprocess.CompletedProcess(
                args=[], returncode=0, stdout=b"git version 2.40.0\n", stderr=b"",
            ),
        )
        result = await svc.check_git_available()
        assert result is None

    async def test_git_not_found(self, monkeypatch):
        """shutil.which 返回 None → 返回含"未找到 git"的错误信息。"""
        svc = PreflightService(gateway=None, store=None)
        monkeypatch.setattr("shutil.which", lambda _: None)
        result = await svc.check_git_available()
        assert result is not None
        assert "未找到 git" in result

    async def test_git_nonzero_exit(self, monkeypatch):
        """git 退出码非零 → 返回含"git 不可用"的错误信息。"""
        import subprocess

        svc = PreflightService(gateway=None, store=None)
        monkeypatch.setattr("shutil.which", lambda _: "/usr/bin/git")
        monkeypatch.setattr(
            "subprocess.run",
            lambda *a, **kw: subprocess.CompletedProcess(
                args=[], returncode=1, stdout=b"", stderr=b"unknown option",
            ),
        )
        result = await svc.check_git_available()
        assert result is not None
        assert "git 不可用" in result


def _addrinfo(ip: str):
    def _fake(*_args, **_kwargs):
        return [(None, None, None, None, (ip, 443))]

    return _fake


@pytest.mark.asyncio
async def test_research_network_flags_reserved_range(monkeypatch) -> None:
    monkeypatch.setattr("socket.getaddrinfo", _addrinfo("198.18.0.1"))
    result = await PreflightService(gateway=None, store=None).check_research_network()
    assert result == "RESEARCH_DNS_RESERVED_RANGE"


@pytest.mark.asyncio
async def test_research_network_public_address_is_clear(monkeypatch) -> None:
    monkeypatch.setattr("socket.getaddrinfo", _addrinfo("93.184.215.14"))
    result = await PreflightService(gateway=None, store=None).check_research_network()
    assert result is None


@pytest.mark.asyncio
async def test_research_network_oserror_is_clear(monkeypatch) -> None:
    def _boom(*_args, **_kwargs):
        raise OSError("dns unavailable")

    monkeypatch.setattr("socket.getaddrinfo", _boom)
    result = await PreflightService(gateway=None, store=None).check_research_network()
    assert result is None


@pytest.mark.asyncio
async def test_research_network_skips_dns_when_private_urls_allowed(monkeypatch) -> None:
    def _boom(*_args, **_kwargs):
        raise AssertionError("getaddrinfo should not run")

    monkeypatch.setattr("socket.getaddrinfo", _boom)
    monkeypatch.setattr(
        "mo_api.config.get_settings",
        lambda: types.SimpleNamespace(web_research_allow_private_urls=True),
    )
    result = await PreflightService(gateway=None, store=None).check_research_network()
    assert result is None

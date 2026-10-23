"""执行前前置检查服务（F-005）。

在执行任务前验证必需的模型能力、API 密钥、外部工具是否就绪，
避免执行到中途才因配置缺失而失败。
"""

from __future__ import annotations

import ipaddress
import logging
import shutil
import subprocess

_PROBE_HOST = "example.com"
_FAKE_IP_NET = ipaddress.ip_network("198.18.0.0/15")

logger = logging.getLogger("mo_api.preflight")

from ..adapters.model_gateway.gateway import ModelGateway
from ..adapters.model_gateway.profiles import ModelConfigError, ProfileStore
from ..models.model import ModelRole


class PreflightError(Exception):
    """前置检查失败。"""


class PreflightService:
    def __init__(self, gateway: ModelGateway, store: ProfileStore) -> None:
        self.gateway = gateway
        self.store = store

    def check_required_model_profiles(self) -> list[str]:
        """Check thinking and fast role cards exist and have API keys."""
        errors: list[str] = []
        for role in (ModelRole.THINKING, ModelRole.FAST):
            try:
                profile = self.store.profile_for_role(role)
            except ModelConfigError as exc:
                errors.append(f"缺少角色配置 {role.value}: {exc}")
                continue
            if not self.store.has_api_key(profile):
                errors.append(
                    f"缺少 API 密钥：请在「设置 → API 密钥」中填写，或设置环境变量 {profile.api_key_env}"
                )
        return errors

    def check_ingest_content_limit(self) -> str | None:
        """Safe code when the content-byte limit is outside the shared contract."""
        from ..adapters.repo_ingest.worker_contract import (
            IngestLimitError,
            validate_max_content_bytes,
        )
        from ..config import get_settings

        try:
            validate_max_content_bytes(get_settings().repo_ingest_max_bytes)
        except IngestLimitError:
            return "INGEST_LIMIT_INVALID"
        return None

    def check_local_repo_embedding_cache(self) -> str | None:
        """Return a safe code when the local ONNX cache is absent. Never downloads."""
        from .repo_ingest_metrics import onnx_minilm_cache_present

        if onnx_minilm_cache_present():
            return None
        return "EMBEDDING_MODEL_CACHE_MISSING"

    async def check_git_available(self) -> str | None:
        """检查 git 是否可用。返回错误信息或 None。

        使用 subprocess.run 而非 asyncio.create_subprocess_exec，
        以兼容所有平台的 asyncio 事件循环。
        """
        import asyncio

        git_path = shutil.which("git")
        if git_path is None:
            return "未找到 git。请安装 Git（https://git-scm.com/）并确保其在 PATH 中。"

        try:
            result = await asyncio.to_thread(
                subprocess.run,
                [git_path, "--version"],
                capture_output=True,
                timeout=10,
            )
            if result.returncode != 0:
                err = result.stderr.decode(errors="replace").strip()
                return f"git 不可用：{err or f'退出码 {result.returncode}'}"
            version = result.stdout.decode(errors="replace").strip()
            logger.info("git version: %s", version)
            return None
        except FileNotFoundError:
            return "未找到 git。请安装 Git（https://git-scm.com/）并确保其在 PATH 中。"
        except Exception as exc:
            return f"无法检查 git 可用性：{type(exc).__name__}: {exc}"

    async def check_research_network(self) -> str | None:
        """Return a safe code when public DNS resolves to reserved space. Never blocks."""
        import asyncio
        import socket

        from ..config import get_settings

        from . import network_config

        if getattr(get_settings(), "web_research_allow_private_urls", False) or network_config.trust_fake_ip():
            return None
        try:
            infos = await asyncio.wait_for(
                asyncio.to_thread(
                    socket.getaddrinfo,
                    _PROBE_HOST,
                    443,
                    type=socket.SOCK_STREAM,
                ),
                timeout=5,
            )
        except (OSError, asyncio.TimeoutError):
            return None
        for info in infos:
            address = ipaddress.ip_address(str(info[4][0]).split("%", 1)[0])
            if network_config.is_fake_ip(str(address)) or address.is_private or address.is_reserved:
                return "RESEARCH_DNS_RESERVED_RANGE"
        return None

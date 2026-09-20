"""模型 profile 加载与存储（PRD F-012）。"""

from __future__ import annotations

import json
import os
from functools import lru_cache
from pathlib import Path

from ...config import get_settings
from ...models.model import ModelProfile, ModelProfilesConfig, ModelRole


class ModelConfigError(Exception):
    """模型配置错误（缺 profile / 缺能力 / 缺 key）。"""


_THINKING_ROUTES = ("planning", "reasoning", "report", "report_editor")
_FAST_ROUTES = (
    "summarize",
    "classify",
    "report_outline",
    "report_section",
    "report_grounding",
    "report_pedagogy",
)


def derive_default_routes(roles: dict[str, str]) -> dict[str, str]:
    """Derive logical route → profile id map from the four env role slots."""
    try:
        thinking = roles[ModelRole.THINKING.value]
        fast = roles[ModelRole.FAST.value]
        vision = roles[ModelRole.VISION.value]
        embedding = roles[ModelRole.EMBEDDING.value]
    except KeyError as exc:
        raise ModelConfigError(f"incomplete model roles: missing {exc.args[0]}") from exc

    routes: dict[str, str] = {}
    for key in _THINKING_ROUTES:
        routes[key] = thinking
    for key in _FAST_ROUTES:
        routes[key] = fast
    routes["vision"] = vision
    routes["embedding"] = embedding
    return routes


def roles_from_settings() -> dict[str, str]:
    settings = get_settings()
    return {
        ModelRole.THINKING.value: settings.model_role_thinking,
        ModelRole.FAST.value: settings.model_role_fast,
        ModelRole.VISION.value: settings.model_role_vision,
        ModelRole.EMBEDDING.value: settings.model_role_embedding,
    }


def load_profiles(path: str | Path) -> ModelProfilesConfig:
    profile_path = Path(path)
    if not profile_path.is_file():
        raise ModelConfigError(
            "model profiles file not found; set MODEL_PROFILES_PATH or add model_profiles.json"
        )
    try:
        raw = json.loads(profile_path.read_text(encoding="utf-8"))
        return ModelProfilesConfig.model_validate(raw)
    except (json.JSONDecodeError, ValueError) as exc:
        raise ModelConfigError("invalid model profiles configuration") from exc


class ProfileStore:
    def __init__(
        self,
        config: ModelProfilesConfig,
        *,
        roles: dict[str, str] | None = None,
    ) -> None:
        self._config = config
        self._by_id = {p.id: p for p in config.profiles}
        self._roles = dict(roles) if roles is not None else roles_from_settings()

    @property
    def roles(self) -> dict[str, str]:
        return dict(self._roles)

    @property
    def default_routes(self) -> dict[str, str]:
        return derive_default_routes(self._roles)

    def all(self) -> list[ModelProfile]:
        return list(self._config.profiles)

    def by_id(self, profile_id: str) -> ModelProfile | None:
        return self._by_id.get(profile_id)

    def profile_for_role(self, role: str | ModelRole) -> ModelProfile:
        role_key = role.value if isinstance(role, ModelRole) else role
        profile_id = self._roles.get(role_key)
        if not profile_id:
            raise ModelConfigError(f"unknown model role: {role_key}")
        profile = self.by_id(profile_id)
        if profile is None:
            raise ModelConfigError(
                f"role {role_key} points to unknown profile: {profile_id}"
            )
        return profile

    def has_api_key(self, profile: ModelProfile) -> bool:
        value = os.environ.get(profile.api_key_env, "").strip()
        return bool(value)

    def resolve_base_url(self, profile: ModelProfile) -> str | None:
        if profile.base_url:
            return profile.base_url
        if profile.base_url_env:
            return os.environ.get(profile.base_url_env, "").strip() or None
        return None

    def resolve_api_key(self, profile: ModelProfile) -> str:
        key = os.environ.get(profile.api_key_env, "").strip()
        if not key:
            raise ModelConfigError(
                f"API key not configured: set environment variable {profile.api_key_env}"
            )
        return key


@lru_cache
def get_profile_store() -> ProfileStore:
    settings = get_settings()
    config = load_profiles(settings.model_profiles_path)
    return ProfileStore(config, roles=roles_from_settings())


def reset_profiles_cache() -> None:
    if hasattr(get_profile_store, "cache_clear"):
        get_profile_store.cache_clear()

"""Default vision slot uses DeepSeek (no Kimi key required)."""

from __future__ import annotations

from pathlib import Path

from mo_api.adapters.model_gateway.gateway import ModelGateway
from mo_api.adapters.model_gateway.profiles import ProfileStore, load_profiles
from mo_api.config import Settings

_PROFILES = Path(__file__).resolve().parents[3] / "model_profiles.json"


def test_default_vision_role_is_deepseek_with_vision_capability(monkeypatch) -> None:
    monkeypatch.delenv("MODEL_ROLE_VISION", raising=False)
    default_role = Settings.model_fields["model_role_vision"].default
    assert default_role == "deepseek-vision"

    config = load_profiles(_PROFILES)
    store = ProfileStore(
        config,
        roles={
            "thinking": "deepseek-flash",
            "fast": "deepseek-flash",
            "vision": default_role,
            "embedding": "qwen-embedding-vision-flash",
        },
    )
    profile = ModelGateway(store).select(need_vision=True)
    assert profile.id == "deepseek-vision"
    assert profile.provider == "deepseek"
    assert profile.api_key_env == "DEEPSEEK_API_KEY"
    assert profile.capabilities.vision is True

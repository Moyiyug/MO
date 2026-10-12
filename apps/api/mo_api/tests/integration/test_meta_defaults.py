"""Server permission defaults and GET /api/meta/defaults."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from mo_api.config import Settings

_PERMISSION_ENV = (
    "DEFAULT_ALLOW_WEB_SEARCH",
    "DEFAULT_ALLOW_REPO_CLONE",
    "DEFAULT_ALLOW_SMOKE_TEST",
    "DEFAULT_ALLOW_DEPENDENCY_INSTALL",
)


def _settings(*, allow_web_search: bool) -> SimpleNamespace:
    return SimpleNamespace(
        default_allow_web_search=allow_web_search,
        default_allow_repo_clone=True,
        default_allow_smoke_test=False,
        default_allow_dependency_install=False,
    )


@pytest.mark.asyncio
async def test_meta_defaults_match_configured_permission_defaults(
    client, monkeypatch
) -> None:
    for name in _PERMISSION_ENV:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(
        "mo_api.config.get_settings", lambda: Settings(_env_file=None)
    )

    response = await client.get("/api/meta/defaults")
    assert response.status_code == 200
    permissions = response.json()["permissions"]
    assert permissions["allow_repo_clone"] is True
    assert permissions["allow_web_search"] is False

    schema = (await client.get("/openapi.json")).json()
    assert "/api/meta/defaults" in schema["paths"]
    assert "get" in schema["paths"]["/api/meta/defaults"]


@pytest.mark.asyncio
async def test_omitted_permissions_follow_settings_and_explicit_permissions_win(
    client, monkeypatch
) -> None:
    monkeypatch.setattr(
        "mo_api.config.get_settings", lambda: _settings(allow_web_search=True)
    )

    defaults = await client.get("/api/meta/defaults")
    assert defaults.status_code == 200
    assert defaults.json()["permissions"]["allow_web_search"] is True

    created = await client.post(
        "/api/tasks",
        json={"goal": "使用服务端默认权限", "repo_urls": []},
    )
    assert created.status_code == 201
    task_id = created.json()["task_id"]
    detail = await client.get(f"/api/tasks/{task_id}")
    assert detail.status_code == 200
    assert detail.json()["permissions"]["allow_web_search"] is True

    explicit = await client.post(
        "/api/tasks",
        json={
            "goal": "请求显式关闭联网",
            "repo_urls": [],
            "permissions": {
                "allow_web_search": False,
                "allow_repo_clone": True,
                "allow_smoke_test": False,
                "allow_dependency_install": False,
            },
        },
    )
    assert explicit.status_code == 201
    explicit_id = explicit.json()["task_id"]
    explicit_detail = await client.get(f"/api/tasks/{explicit_id}")
    assert explicit_detail.json()["permissions"]["allow_web_search"] is False

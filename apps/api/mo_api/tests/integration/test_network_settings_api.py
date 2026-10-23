"""Settings → 网络 API: saved in the DB (overrides .env), read at call time, no restart."""

from __future__ import annotations

from mo_api.services import network_config as nc


async def test_put_and_get_network_settings(client, engine, monkeypatch):
    monkeypatch.setattr("mo_api.storage.db.get_engine", lambda: engine)
    monkeypatch.setattr(nc, "_load_from_db", nc._load_from_db_impl)
    response = await client.put("/api/settings/network", json={"mode": "custom", "proxy_url": "127.0.0.1:7890", "trust_fake_ip": True})
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["mode"] == "custom" and body["effective_proxy"] == "http://127.0.0.1:7890"
    assert body["effective_trust_fake_ip"] is True
    assert nc.effective_proxy() == "http://127.0.0.1:7890"  # takes effect immediately
    nc.reset_cache()  # simulate a restart: value comes back from the DB
    assert (await client.get("/api/settings/network")).json()["mode"] == "custom"
    bad = await client.put("/api/settings/network", json={"mode": "custom", "proxy_url": "ftp://x:1"})
    assert bad.status_code == 422 and "socks5" in bad.json()["detail"]


async def test_detect_endpoint(client, monkeypatch):
    async def fake_detect(**kw):
        return {"targets": [], "recommendation": {"mode": "auto"}}

    monkeypatch.setattr(nc, "detect", fake_detect)
    response = await client.post("/api/settings/network/detect", json={})
    assert response.json()["recommendation"]["mode"] == "auto"

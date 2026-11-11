from types import SimpleNamespace

import httpx
import pytest

from mo_api.kernel.tools.schema import ToolContext, ToolError
from mo_api.repro import tools
from mo_api.services import network_config, notebook_ingest


async def test_download_validates_redirect_before_request(monkeypatch):
    async def guard_public(host, port):
        assert (host, port) == ("example.org", 443)

    requested = []

    def response(request):
        requested.append(str(request.url))
        return httpx.Response(302, headers={"location": "http://127.0.0.1/file"})

    monkeypatch.setattr(notebook_ingest, "_guard_host", guard_public)
    async with httpx.AsyncClient(transport=httpx.MockTransport(response)) as client:
        with pytest.raises(ToolError) as exc:
            await tools._head_size(client, "https://example.org/file")
    assert exc.value.code == "URL_BLOCKED"
    assert requested == ["https://example.org/file"]


@pytest.mark.parametrize("failure", ["DOWNLOAD_HASH_MISMATCH", "DOWNLOAD_SIZE_CHANGED"])
async def test_download_preserves_existing_file_on_integrity_failure(tmp_path, monkeypatch, failure):
    async def guard_public(host, port):
        assert (host, port) == ("example.org", 443)

    async def approve(request):
        return "allowed-once"

    def response(request):
        if request.method == "HEAD":
            return httpx.Response(200, headers={"content-length": "2" if failure.endswith("CHANGED") else "3"})
        return httpx.Response(200, content=b"new")

    monkeypatch.setattr(notebook_ingest, "_guard_host", guard_public)
    monkeypatch.setattr(network_config, "httpx_kwargs", lambda **kwargs: kwargs)
    create_client = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kwargs: create_client(
        transport=httpx.MockTransport(response), **kwargs))
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    (workspace / "model").write_bytes(b"original")
    ctx = ToolContext("session", "call", str(workspace),
                      {"repro_run": object(), "approvals": SimpleNamespace(request=approve)})
    with pytest.raises(ToolError) as exc:
        await tools._fetch_asset(ctx, tools.AssetArgs(url="https://example.org/file", dest="model", sha256="0" * 64))
    assert exc.value.code == failure
    assert (workspace / "model").read_bytes() == b"original"
    assert sorted(path.name for path in workspace.iterdir()) == ["model"]

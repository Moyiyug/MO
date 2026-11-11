import asyncio
import shutil
import sys

import pytest

from mo_api.kernel.permissions.egress import EgressProxy


async def _origin():
    async def handle(r, w):
        await r.readuntil(b"\r\n\r\n")
        w.write(b"HTTP/1.1 200 OK\r\nContent-Length: 5\r\nConnection: close\r\n\r\nhello")
        await w.drain()
        w.close()
    srv = await asyncio.start_server(handle, "127.0.0.1", 0)
    return srv, srv.sockets[0].getsockname()[1]


async def _get(proxy_port, token, url):
    import base64
    r, w = await asyncio.open_connection("127.0.0.1", proxy_port)
    auth = base64.b64encode(f"{token}:x".encode()).decode()
    w.write(f"GET {url} HTTP/1.1\r\nHost: x\r\nProxy-Authorization: Basic {auth}\r\n\r\n".encode())
    await w.drain()
    data = await r.read()
    w.close()
    return data.decode()


async def test_proxy_allows_whitelist_and_grant_and_records_denials():
    srv, port = await _origin()
    proxy = EgressProxy(whitelist=("localhost",))
    await proxy.start()
    try:
        tok = proxy.open_call()
        assert "hello" in await _get(proxy.port, tok, f"http://localhost:{port}/")
        assert "403" in await _get(proxy.port, tok, f"http://127.0.0.1:{port}/")
        grant = proxy.close_call(tok)
        assert grant.denied == ["127.0.0.1"] and grant.allowed == ["localhost"]
        tok2 = proxy.open_call(["127.0.0.1"])
        assert "hello" in await _get(proxy.port, tok2, f"http://127.0.0.1:{port}/")
        proxy.close_call(tok2)
        # no/unknown credential: denied even for whitelisted hosts (fail closed)
        assert "403" in await _get(proxy.port, "nope", f"http://localhost:{port}/")
    finally:
        await proxy.close()
        srv.close()


CURL = "curl.exe" if sys.platform.startswith("win") else "curl"  # PowerShell 5.1 aliases curl


@pytest.mark.skipif(not shutil.which(CURL), reason="needs curl")
async def test_bash_egress_denial_escalates_once(tmp_path):
    from mo_api.kernel.permissions.approvals import ApprovalService
    from mo_api.kernel.hooks import HookBus
    from mo_api.kernel.sandbox.policy import SessionSandboxState
    from mo_api.kernel.sandbox.seam import SandboxProvider
    from mo_api.kernel.tools.builtin.bash import BashArgs, bash_handler
    from mo_api.kernel.tools.schema import ToolContext

    srv, port = await _origin()
    proxy = EgressProxy(whitelist=())
    await proxy.start()
    asked = []

    class Approvals:
        async def request(self, req):
            asked.append(req)
            return "allowed-once"

    ctx = ToolContext(session_id="s", call_id="c1", services={
        "sandbox_state": SessionSandboxState("danger-full-access", str(tmp_path)),
        "sandbox_provider": SandboxProvider([]), "egress": proxy, "approvals": Approvals()})
    try:
        out = await bash_handler(ctx, BashArgs(command=f"{CURL} -s http://127.0.0.1:{port}/"))
    finally:
        await proxy.close()
        srv.close()
    assert len(asked) == 1 and asked[0].detail["network"] == ["127.0.0.1"]
    # PowerShell's output pipeline appends a newline; the runner now preserves it
    # as evidence instead of stripping both ends of all command output.
    assert out["stdout"].rstrip("\r\n") == "hello" and "network_blocked" not in out

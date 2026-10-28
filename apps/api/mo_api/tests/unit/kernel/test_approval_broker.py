import asyncio

import pytest

from mo_api.kernel.hooks import HookBus
from mo_api.kernel.permissions.approvals import ApprovalRequest, ApprovalService
from mo_api.kernel.permissions.broker import ApprovalBroker


def _svc(broker):
    svc = ApprovalService(HookBus())
    svc.add_answerer(broker.answer)
    return svc


async def _wait_pending(broker):
    for _ in range(100):
        if broker.list():
            return broker.list()
        await asyncio.sleep(0.01)
    raise AssertionError("no pending")


@pytest.mark.parametrize("outcome", ["allowed-once", "rejected"])
def test_client_answer_reaches_gate(outcome):
    async def go():
        broker = ApprovalBroker()
        req = ApprovalRequest("s1", "bash", call_id="c1", reason="net", kind="network",
                              detail={"network": ["x.com"], "command": "curl x.com"})
        task = asyncio.create_task(_svc(broker).request(req))
        items = await _wait_pending(broker)
        assert items[0]["detail"]["network"] == ["x.com"] and items[0]["kind"] == "network"
        assert broker.list("other") == []
        assert broker.resolve(items[0]["id"], outcome)
        assert await task == outcome
        assert broker.list() == [] and not broker.resolve(items[0]["id"], outcome)
    asyncio.run(go())


def test_timeout_fails_closed_and_bad_outcome_rejected():
    async def go():
        broker = ApprovalBroker(timeout=0.05)
        assert await _svc(broker).request(ApprovalRequest("s", "bash")) == "unavailable"
        with pytest.raises(ValueError):
            broker.resolve("x", "allow-always")
    asyncio.run(go())


def test_cancel_wins():
    async def go():
        broker = ApprovalBroker()
        cancel = asyncio.Event()
        task = asyncio.create_task(_svc(broker).request(ApprovalRequest("s", "bash"), cancel=cancel))
        await _wait_pending(broker)
        cancel.set()
        assert await task == "cancelled"
        await asyncio.sleep(0)
        assert broker.list() == []
    asyncio.run(go())

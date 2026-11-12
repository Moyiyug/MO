"""Follow-ups in one reproduction round share its approved allowance."""

from pathlib import Path

import pytest

from mo_api.kernel.hooks import HookBus
from mo_api.kernel.limits import Limits
from mo_api.kernel.messages import ProviderReply, Usage
from mo_api.kernel.provider import ScriptedProvider
from mo_api.kernel.session.model import AgentSession
from mo_api.kernel.tools.registry import ToolSet
from mo_api.repro.service import ReproRun, ReproService


def make_run(monkeypatch, replies):
    service = ReproService()
    run = ReproRun("budget-test", "budget-test", "test", "fixture", None, "", Path.cwd())
    monkeypatch.setattr(run, "_db_run", lambda: None)
    run.session = AgentSession(system_prompt="fixture", toolset=ToolSet.of([]))
    run.hooks = HookBus()
    run.hooks.on("*", lambda event: service._observe(run, event))
    provider = ScriptedProvider(replies)
    run.session.services["provider"] = provider
    return service, run, provider


async def test_nudge_and_wrapup_cannot_reset_round_step_budget(monkeypatch):
    service, run, provider = make_run(monkeypatch, [ProviderReply("unfinished") for _ in range(4)])
    await service._round(run, "start", Limits(max_steps=1))
    assert len(provider.requests) == 1
    assert run.status == "blocked" and run.stop == "limit:max_steps"


async def test_wrapup_cannot_spend_after_combined_round_cost_limit(monkeypatch):
    service, run, provider = make_run(monkeypatch, [
        ProviderReply("unfinished", usage=Usage(prompt_tokens=n)) for n in (20_000, 60_000, 10_000)
    ])
    await service._round(run, "start", Limits(max_steps=20, max_cost_usd=.02))
    # Usage is reported after a response: the second response crosses the stop line,
    # but no fresh wrap-up allowance may authorize a third paid request.
    assert len(provider.requests) == 2
    assert run.cost_usd() == .024
    assert run.status == "blocked" and run.stop == "limit:max_cost"


async def test_model_retry_keeps_the_same_round_budget(monkeypatch):
    from mo_api.adapters.model_gateway.gateway import ModelCallError
    from mo_api.repro import service as service_module

    def fail(_):
        raise ModelCallError("temporary fixture failure")

    async def no_sleep(_):
        pass

    monkeypatch.setattr(service_module.asyncio, "sleep", no_sleep)
    service, run, provider = make_run(monkeypatch, [ProviderReply("unfinished"), fail,
                                                   ProviderReply("still unfinished"), ProviderReply("extra")])
    await service._round(run, "start", Limits(max_steps=2))
    assert len(provider.requests) == 3  # Two replies and one failed transport attempt.
    assert run.rounds == 1 and run._model_retries == 1
    assert run.status == "blocked" and run.stop == "limit:max_steps"


async def test_billed_failed_model_response_is_charged_to_the_same_round(monkeypatch):
    from mo_api.adapters.model_gateway.gateway import ModelCallError, _usage_sink
    from mo_api.kernel.provider import GatewayProvider

    class Gateway:
        calls = 0

        async def complete_recipe_with_tools(self, *_args, **_kwargs):
            self.calls += 1
            _usage_sink.get().append({"prompt_tokens": 100_000})
            raise ModelCallError("invalid response after provider metering")

    svc, run, _ = make_run(monkeypatch, [])
    gateway = Gateway()
    run.session.services["provider"] = GatewayProvider(gateway)
    await svc._round(run, "start", Limits(max_steps=10, max_cost_usd=.02))
    assert gateway.calls == 1 and run.requests == 1
    assert run.cost_usd() == .03 and run.status == "blocked" and run.stop == "limit:max_cost"


def test_live_list_keeps_verification_scope(monkeypatch):
    service, run, _ = make_run(monkeypatch, [])
    run.verdict = "reproduced"
    run.verification = {"target_verified": True}
    run.verification_target = {"kind": "readme_example"}
    service.runs[run.id] = run
    monkeypatch.setattr(service, "_db_list", lambda: [])
    item = service.list()[0]
    assert item["verification"] == {"target_verified": True}
    assert item["verification_target"]["kind"] == "readme_example"

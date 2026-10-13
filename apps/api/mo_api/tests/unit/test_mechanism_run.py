"""Orchestrator tests. The gateway and snapshot loader are fakes."""

import json
from types import SimpleNamespace

import pytest

from mo_api.adapters.model_gateway.structured import StructuredReply
from mo_api.models.mechanism import RepoMechanism
from mo_api.services.mechanism import run as run_module
from mo_api.services.mechanism.run import explain_repo, run_mechanism_explainer
from mo_api.tests.unit.fixtures_mechanism import HNSW_LIKE, source_for


class _Gateway:
    def __init__(self, error: BaseException | None = None) -> None:
        self.calls: list[str] = []
        self.error = error

    async def complete_recipe_structured(self, recipe, messages, tool_name, schema):
        self.calls.append(recipe)
        if self.error is not None:
            raise self.error
        if recipe == "mechanism.summarize":
            body = {
                "params": [],
                "highlights": [],
                "misconceptions": [],
                "one_line": "先建索引再查询近邻",
            }
        else:
            user = json.loads(messages[1]["content"])
            body = {
                "analogy": "像把书放进多层书架",
                "steps": [
                    {
                        "step_id": step["step_id"],
                        "title": "决定层数",
                        "what": "这一步完成当前函数的工作。",
                        "inputs": ["输入"],
                        "outputs": ["输出"],
                        "why": "因为要先完成这一步",
                        "params": [],
                        "chosen_candidate": "",
                    }
                    for step in user["steps"]
                ],
            }
        return StructuredReply(
            text=json.dumps(body, ensure_ascii=False),
            finish_reason="stop",
            mode="json_object",
        )


class _Store:
    async def query_repo(self, source_uri, text, n=5):
        return []


class _Evidence:
    def add(self, item):
        return item.id


class _Bus:
    def __init__(self) -> None:
        self.events = []

    async def publish(self, event):
        self.events.append(event)
        return event


class _Session:
    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def commit(self):
        return None


class _Repository:
    def __init__(self, session) -> None:
        self.saved = []
        self.cached = None

    def _find(self, task_id, plan_version, source_uri, fingerprint):
        return self.cached

    def save(self, task_id, plan_version, repo, fingerprint):
        self.saved.append(repo)
        return "saved"


def _settings(**overrides):
    values = dict(
        mechanism_explainer=True,
        mechanism_max_repos=2,
        mechanism_max_paths=2,
        mechanism_max_files=18,
        mechanism_max_functions=10,
        mechanism_max_steps_per_path=8,
        mechanism_trace_depth=4,
        mechanism_max_calls=6,
        mechanism_signature_map_tokens=2000,
        mechanism_snippet_chars=2400,
        mechanism_entry_overrides={},
    )
    values.update(overrides)
    return SimpleNamespace(**values)


def _ctx(gateway):
    return SimpleNamespace(
        task_id="task",
        model_gateway=gateway,
        evidence_service=_Evidence(),
        event_bus=_Bus(),
    )


def _patch_source(monkeypatch, calls: list):
    def _load(task_id, plan_version, url):
        calls.append(url)
        return source_for(HNSW_LIKE, uri=url)

    monkeypatch.setattr(run_module, "load_source", _load)


def _patch_repo(monkeypatch, repository: _Repository):
    monkeypatch.setattr(run_module, "_repository_session", lambda: _Session())
    monkeypatch.setattr(
        "mo_api.storage.mechanism_repository.MechanismRepository",
        lambda session: repository,
    )


@pytest.mark.asyncio
async def test_switch_off_does_nothing(monkeypatch):
    calls: list = []
    gateway = _Gateway()
    _patch_source(monkeypatch, calls)
    monkeypatch.setattr("mo_api.config.get_settings", lambda: _settings(mechanism_explainer=False))
    found = await run_mechanism_explainer(
        task_id="task",
        plan_version=1,
        urls=["https://example.com/hnswlib"],
        topic="hnsw",
        ctx=_ctx(gateway),
        store=_Store(),
    )
    assert found == []
    assert calls == []
    assert gateway.calls == []


@pytest.mark.asyncio
async def test_hnsw_like_end_to_end_calls_bounded(monkeypatch):
    calls: list = []
    gateway = _Gateway()
    _patch_source(monkeypatch, calls)
    repo = await explain_repo(
        task_id="task",
        plan_version=1,
        url="https://example.com/hnswlib",
        topic="hnsw",
        gateway=gateway,
        store=_Store(),
        evidence_service=_Evidence(),
        settings=_settings(),
    )
    assert len(gateway.calls) <= 4
    assert repo.status == "ok"
    assert any(step.status == "confirmed" for path in repo.paths for step in path.steps)
    assert all(step.locations for path in repo.paths for step in path.steps)


@pytest.mark.asyncio
async def test_cap_zero_all_template_no_calls(monkeypatch):
    _patch_source(monkeypatch, [])
    gateway = _Gateway()
    repo = await explain_repo(
        task_id="task",
        plan_version=1,
        url="https://example.com/hnswlib",
        topic="hnsw",
        gateway=gateway,
        store=_Store(),
        evidence_service=_Evidence(),
        settings=_settings(mechanism_max_calls=0),
    )
    assert gateway.calls == []
    assert repo.coverage.capped is True
    steps = [step for path in repo.paths for step in path.steps]
    assert steps
    assert all(step.status == "template" for step in steps)


@pytest.mark.asyncio
async def test_network_error_degrades_to_template(monkeypatch):
    _patch_source(monkeypatch, [])
    repo = await explain_repo(
        task_id="task",
        plan_version=1,
        url="https://example.com/hnswlib",
        topic="hnsw",
        gateway=_Gateway(error=ConnectionError("offline")),
        store=_Store(),
        evidence_service=_Evidence(),
        settings=_settings(),
    )
    steps = [step for path in repo.paths for step in path.steps]
    assert steps
    assert all(step.status == "template" for step in steps)
    assert repo.status == "partial"


@pytest.mark.asyncio
async def test_same_fingerprint_reuses_record_no_calls(monkeypatch):
    calls: list = []
    gateway = _Gateway()
    _patch_source(monkeypatch, calls)
    cached = RepoMechanism(source_uri="https://example.com/hnswlib", repo_name="hnswlib", status="ok")
    repository = _Repository(None)
    repository.cached = cached
    _patch_repo(monkeypatch, repository)
    monkeypatch.setattr("mo_api.config.get_settings", lambda: _settings())
    found = await run_mechanism_explainer(
        task_id="task",
        plan_version=1,
        urls=["https://example.com/hnswlib"],
        topic="hnsw",
        ctx=_ctx(gateway),
        store=_Store(),
    )
    assert found == [cached]
    assert gateway.calls == []
    assert repository.saved == []


@pytest.mark.asyncio
async def test_exception_returns_failed_not_raise(monkeypatch):
    def _boom(task_id, plan_version, url):
        raise RuntimeError("snapshot blew up")

    monkeypatch.setattr(run_module, "load_source", _boom)
    repo = await explain_repo(
        task_id="task",
        plan_version=1,
        url="https://example.com/hnswlib",
        topic="hnsw",
        gateway=_Gateway(),
        store=_Store(),
        evidence_service=_Evidence(),
        settings=_settings(),
    )
    assert repo.status == "failed"
    assert repo.skip_reason == "RuntimeError"


class _NodeEvidence:
    def add(self, item):
        return item.id

    def list_by_task(self, task_id):
        return []


@pytest.mark.asyncio
async def test_hook_failure_does_not_break_node(monkeypatch):
    seen: list[dict] = []

    async def _boom(**kwargs):
        seen.append(kwargs)
        raise RuntimeError("explainer down")

    monkeypatch.setattr("mo_api.services.mechanism.run.run_mechanism_explainer", _boom)
    monkeypatch.setattr(
        "mo_api.workflows.nodes.code_understanding._write_v2_seed",
        lambda *args, **kwargs: None,
    )
    from mo_api.workflows.nodes.code_understanding import _v2_code_understanding

    ctx = SimpleNamespace(
        task_id="task",
        plan_version=2,
        evidence_service=_NodeEvidence(),
        event_bus=_Bus(),
    )
    result = await _v2_code_understanding(
        {"code_insights": [{"type": "kept"}]},
        ctx,
        SimpleNamespace(plan_version=4),
        "task",
        "hnsw",
        [],
    )
    assert result["code_insights"] == [{"type": "kept"}]
    assert result["evidence_items"] == []
    assert seen[0]["plan_version"] == 4
    assert seen[0]["topic"] == "hnsw"
    assert seen[0]["urls"] == []


@pytest.mark.asyncio
async def test_blocked_reason_skips_explainer(monkeypatch):
    seen: list[dict] = []

    async def _boom(**kwargs):
        seen.append(kwargs)
        raise RuntimeError("should not run")

    monkeypatch.setattr("mo_api.services.mechanism.run.run_mechanism_explainer", _boom)
    monkeypatch.setattr(
        "mo_api.workflows.nodes.code_understanding._write_v2_seed",
        lambda *args, **kwargs: None,
    )
    from mo_api.workflows.nodes.code_understanding import _v2_code_understanding

    ctx = SimpleNamespace(
        task_id="task",
        plan_version=2,
        evidence_service=_NodeEvidence(),
        event_bus=_Bus(),
    )
    result = await _v2_code_understanding(
        {"code_insights": []},
        ctx,
        SimpleNamespace(plan_version=4),
        "task",
        "hnsw",
        ["https://example.com/hnswlib"],
        blocked_reason="ambiguous_plan_version",
    )
    assert seen == []
    assert result["code_insights"][0]["reason"] == "ambiguous_plan_version"
    assert "evidence_items" in result

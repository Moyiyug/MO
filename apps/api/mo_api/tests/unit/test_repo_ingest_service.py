"""T4 card prepare / infer / commit and paid-call resume (F-004/F-009/F-012)."""

from __future__ import annotations

from datetime import datetime, timezone

import pytest
from sqlmodel import Session, select

from mo_api.adapters.model_gateway.gateway import ModelCallError, ModelCallFailureKind
from mo_api.agents.repo_card import (
    CARD_PROMPT_VERSION,
    CARD_RECIPE_ID,
    CardOutputInvalid,
    build_repo_card,
    infer_repo_card,
    prepare_repo_card,
)
from mo_api.models.evidence import EvidenceItem
from mo_api.models.repo import RepoDigest
from mo_api.models.repo_ingest import RepoIngestNeedsReview
from mo_api.services.evidence_service import EvidenceService
from mo_api.storage.repo_ingest_repository import RepoIngestConflict
from mo_api.storage.repo_ingest_tables import RepoIngestRecordTable
from mo_api.storage.repositories import EvidenceRepository
from mo_api.storage.tables import EvidenceTable, RepoCardTable


def _rich_digest() -> RepoDigest:
    """LICENSE, dependency manifests, docs, and tests. No model call."""
    content = {
        "README.md": "# Fixture\nInstall from pyproject.toml.\n",
        "LICENSE": "MIT License\nCopyright (c) 2024\n",
        "requirements.txt": "requests>=2.0\nflask==3.0\n",
        "src/main.py": "def main():\n    pass\n",
        "pyproject.toml": (
            "[project]\n"
            'name = "fixture"\n'
            "dependencies = [\"numpy>=1.0\", \"pandas\"]\n"
        ),
        "package.json": (
            '{"name":"fixture","scripts":{"test":"pytest"},'
            '"dependencies":{"left-pad":"1.0.0"}}\n'
        ),
        "docs/index.md": "# Docs\n",
        "tests/test_main.py": "def test_main():\n    pass\n",
    }
    return RepoDigest(
        summary="A test repository for deterministic card fields",
        tree="\n".join(sorted(content)),
        content=content,
        source_uri="https://github.com/o/r",
    )


def _plain_digest() -> RepoDigest:
    """Digest whose text does not trigger project-type inference."""
    return RepoDigest(
        summary="A test repository",
        tree="src/main.py\nREADME.md\nLICENSE",
        content={
            "README.md": "# Test Repo",
            "LICENSE": "MIT License\nCopyright (c) 2024",
            "requirements.txt": "requests>=2.0\nflask==3.0",
            "src/main.py": "def main(): pass",
            "tests/test_main.py": "def test_main(): pass",
            "docs/index.md": "# Docs",
        },
        source_uri="https://github.com/o/r",
    )


class _Gateway:
    def __init__(self, result: str | None = None, error: Exception | None = None) -> None:
        self.result = result or (
            '{"project_type":"library","entrypoints":["main.py"],"risks":["low coverage"]}'
        )
        self.error = error
        self.call_count = 0
        self.recipe_ids: list[str] = []

    def profile_id_for_role(self, _role: object) -> str:
        return "fake-fast"

    async def complete_recipe(self, recipe_id, messages, **kwargs):
        self.call_count += 1
        self.recipe_ids.append(recipe_id)
        if self.error is not None:
            raise self.error
        return self.result


def _signature(item: EvidenceItem) -> tuple[object, ...]:
    return (
        item.source_type,
        item.source_uri,
        item.locator,
        item.quote_or_summary,
        item.strength,
    )


def _table_counts(engine) -> tuple[int, int, int]:
    with Session(engine) as session:
        cards = len(session.exec(select(RepoCardTable)).all())
        evidence = len(session.exec(select(EvidenceTable)).all())
        records = len(session.exec(select(RepoIngestRecordTable)).all())
    return cards, evidence, records


@pytest.fixture
def ingest_harness(engine, tmp_path):
    from mo_api.tests.helpers.repo_ingest import ingest_harness as build_harness

    return build_harness(engine, tmp_path)


@pytest.mark.asyncio
async def test_prepare_repo_card_matches_builder_without_writes(engine) -> None:
    """Deterministic fields match the builder. Prepare writes nothing and calls no model."""
    digest = _rich_digest()
    task_id = "prepare-pure"
    before = _table_counts(engine)
    first = prepare_repo_card(task_id, digest)
    second = prepare_repo_card(task_id, digest)
    assert _table_counts(engine) == before
    assert _signature_set(first) == _signature_set(second)
    assert "project_type" not in first.field_labels
    assert "entrypoints" not in first.field_labels
    assert "risks" not in first.field_labels
    assert first.card_output is None
    assert first.primary_language == "Python"
    assert first.field_labels["license"] == "fact"
    assert first.field_labels["dependencies"] == "fact"
    assert first.field_labels["docs_paths"] == "fact"
    assert first.field_labels["test_commands"] == "fact"
    assert first.field_labels["primary_language"] == "fact"
    assert first.license is not None and first.license.startswith("MIT")
    assert "requests>=2.0" in first.dependencies
    assert "flask==3.0" in first.dependencies
    assert "numpy>=1.0" in first.dependencies
    assert "pandas" in first.dependencies
    assert "left-pad@1.0.0" in first.dependencies
    assert "README.md" in first.docs_paths
    assert "docs/index.md" in first.docs_paths
    assert "npm test" in first.test_commands
    assert "python -m pytest" in first.test_commands
    locators = {item.locator for item in first.candidate_evidence}
    assert {
        "LICENSE",
        "requirements.txt",
        "pyproject.toml",
        "package.json",
        "docs/index.md",
        "tests/test_main.py",
        "<file-tree>",
    } <= locators

    gateway = _Gateway()
    with Session(engine) as session:
        service = EvidenceService(session)
        card = await build_repo_card(task_id, digest, gateway, service)
        stored = service.list_by_task(task_id)
    assert gateway.recipe_ids == [CARD_RECIPE_ID]
    assert {_signature(item) for item in stored} == _signature_set(first)
    assert card.license == first.license
    assert card.dependencies == list(first.dependencies)
    assert card.docs_paths == list(first.docs_paths)
    assert card.test_commands == list(first.test_commands)
    assert card.primary_language == first.primary_language
    assert card.summary == first.summary
    assert card.repo_name == first.repo_name
    for key in (
        "license",
        "dependencies",
        "docs_paths",
        "test_commands",
        "primary_language",
    ):
        assert card.field_labels[key] == first.field_labels[key]


def _signature_set(draft) -> set[tuple[object, ...]]:
    return {_signature(item) for item in draft.candidate_evidence}


@pytest.mark.asyncio
async def test_infer_does_not_swallow_and_static_fallback_is_explicit() -> None:
    digest = _plain_digest()
    draft = prepare_repo_card("infer-t", digest)
    gateway = _Gateway()
    inferred = await infer_repo_card(draft, digest, gateway)
    assert gateway.call_count == 1
    assert gateway.recipe_ids == [CARD_RECIPE_ID]
    assert inferred.card_output == {
        "project_type": "library",
        "entrypoints": ["main.py"],
        "risks": ["low coverage"],
    }
    assert inferred.field_labels["project_type"] == "inference"
    assert inferred.field_labels["entrypoints"] == "inference"
    assert inferred.field_labels["risks"] == "inference"
    assert inferred.project_type == "library"
    assert inferred.entrypoints == ("main.py",)

    gateway.result = "not-json"
    with pytest.raises(CardOutputInvalid):
        await infer_repo_card(draft, digest, gateway)
    assert gateway.call_count == 2

    gateway.error = ModelCallError(
        kind=ModelCallFailureKind.TIMEOUT,
        code="MODEL_TIMEOUT",
    )
    with pytest.raises(ModelCallError):
        await infer_repo_card(draft, digest, gateway)
    assert gateway.call_count == 3

    static = await infer_repo_card(draft, digest, gateway, static_fallback=True)
    assert gateway.call_count == 3
    assert static.card_output is not None
    assert static.card_output.get("static_fallback") is True
    assert static.field_labels["project_type"] == "pending"
    assert static.project_type is None
    assert static.field_labels["risks"] == "pending"
    assert static.risks == ()
    assert static.entrypoints
    assert static.field_labels["entrypoints"] == "inference"


@pytest.mark.asyncio
async def test_running_metadata_is_stored_before_the_model_call(ingest_harness) -> None:
    h = ingest_harness
    seen: dict[str, object] = {}

    def on_call() -> None:
        record = h.current_record()
        seen["stage"] = dict(record.stages["card"])
        seen["card_output"] = record.card_output
        seen["cards"] = h.card_count()
        seen["published"] = h.published_repo_count()

    h.gateway.on_call = on_call
    await h.run_until("card_output_saved")
    stage = seen["stage"]
    assert isinstance(stage, dict)
    assert stage["status"] == "running"
    assert stage["input_hash"]
    assert stage["recipe_id"] == CARD_RECIPE_ID
    assert stage["profile_id"] == h.gateway.profile_id
    assert stage["prompt_version"] == h.prompt_version
    assert stage["request_dispatched"] == "1"
    assert seen["card_output"] is None
    assert seen["cards"] == 0
    assert seen["published"] == 0
    assert h.prompt_version == CARD_PROMPT_VERSION
    saved = h.current_record()
    assert saved.stages["card"]["status"] == "completed"
    assert saved.card_input_hash == saved.stages["card"]["input_hash"]
    assert saved.card_output == {
        "project_type": "library",
        "entrypoints": ["main.py"],
        "risks": ["low coverage"],
    }
    assert saved.card_id is None
    assert saved.published_collection is None
    assert h.card_count() == 0
    assert h.published_repo_count() == 0


@pytest.mark.asyncio
async def test_resume_reuses_completed_card_output(ingest_harness):
    h = ingest_harness
    await h.run_until("card_output_saved")
    assert h.gateway.call_count == 1
    await h.restart_and_resume()
    assert h.gateway.call_count == 1
    assert h.card_count() == 1
    assert h.published_repo_count() == 1


@pytest.mark.asyncio
async def test_crash_before_request_makes_no_call(ingest_harness) -> None:
    h = ingest_harness
    await h.run_until("before_request")
    assert h.gateway.call_count == 0
    record = h.current_record()
    assert record.stages["card"]["status"] == "running"
    assert record.stages["card"]["request_dispatched"] == "0"
    assert record.card_output is None
    await h.restart_and_resume()
    assert h.gateway.call_count == 1
    assert h.card_count() == 1
    assert h.published_repo_count() == 1


@pytest.mark.asyncio
async def test_request_without_stored_output_needs_review(ingest_harness) -> None:
    h = ingest_harness
    await h.run_until("response_unstored")
    assert h.gateway.call_count == 1
    assert h.card_count() == 0
    assert h.published_repo_count() == 0
    record = h.current_record()
    assert record.stages["card"]["status"] == "needs_review"
    assert record.safe_error_code == "CARD_RESULT_UNKNOWN"
    assert record.card_output is None
    with pytest.raises(RepoIngestNeedsReview) as blocked:
        await h.restart_and_resume()
    assert blocked.value.code == "CARD_RESULT_UNKNOWN"
    assert h.gateway.call_count == 1
    h.approve_card_retry()
    assert h.gateway.call_count == 1
    await h.restart_and_resume()
    assert h.gateway.call_count == 2
    assert h.card_count() == 1
    assert h.published_repo_count() == 1


@pytest.mark.asyncio
async def test_invalid_json_needs_review_until_approval(ingest_harness) -> None:
    h = ingest_harness
    h.gateway.result = "not json"
    with pytest.raises(RepoIngestNeedsReview) as blocked:
        await h.restart_and_resume()
    assert blocked.value.code == "CARD_OUTPUT_INVALID"
    assert h.gateway.call_count == 1
    assert h.card_count() == 0
    assert h.published_repo_count() == 0
    assert h.current_record().card_output is None
    with pytest.raises(RepoIngestNeedsReview):
        await h.restart_and_resume()
    assert h.gateway.call_count == 1
    h.approve_card_retry()
    h.gateway.result = (
        '{"project_type":"library","entrypoints":["main.py"],"risks":["x"]}'
    )
    await h.restart_and_resume()
    assert h.gateway.call_count == 2
    assert h.card_count() == 1
    assert h.published_repo_count() == 1


@pytest.mark.asyncio
async def test_timeout_needs_review_and_does_not_retry(ingest_harness) -> None:
    h = ingest_harness
    h.gateway.error = ModelCallError(
        kind=ModelCallFailureKind.TIMEOUT,
        code="MODEL_TIMEOUT",
    )
    with pytest.raises(RepoIngestNeedsReview) as blocked:
        await h.restart_and_resume()
    assert blocked.value.code == "MODEL_TIMEOUT"
    assert h.gateway.call_count == 1
    assert h.card_count() == 0
    assert "Timeout" not in str(h.current_record().model_dump())
    with pytest.raises(RepoIngestNeedsReview):
        await h.restart_and_resume()
    assert h.gateway.call_count == 1
    assert h.published_repo_count() == 0


@pytest.mark.asyncio
async def test_same_hash_reused_prompt_or_profile_change_calls_again(ingest_harness) -> None:
    h = ingest_harness
    await h.restart_and_resume()
    assert h.gateway.call_count == 1
    assert h.card_count() == 1
    assert h.published_repo_count() == 1
    await h.restart_and_resume()
    assert h.gateway.call_count == 1
    assert h.card_count() == 1

    h.prompt_version = "repo.card_infer.v2"
    await h.restart_and_resume()
    assert h.gateway.call_count == 2
    assert h.current_record().stages["card"]["prompt_version"] == "repo.card_infer.v2"

    h.gateway.profile_id = "other-fast"
    await h.restart_and_resume()
    assert h.gateway.call_count == 3
    assert h.current_record().stages["card"]["profile_id"] == "other-fast"
    assert h.published_repo_count() == 1


@pytest.mark.asyncio
async def test_commit_dedupes_evidence_and_binds_one_card(ingest_harness) -> None:
    h = ingest_harness
    draft = prepare_repo_card(h.task_id, h.digest)
    license_item = next(item for item in draft.candidate_evidence if item.locator == "LICENSE")
    seeded = license_item.model_copy(
        update={"id": "seed-license", "created_at": datetime(2026, 9, 22, tzinfo=timezone.utc)}
    )
    with Session(h.engine) as session:
        EvidenceService(session).add(seeded)
    await h.restart_and_resume()
    assert h.card_count() == 1
    assert h.published_repo_count() == 1
    with Session(h.engine) as session:
        cards = session.exec(
            select(RepoCardTable).where(RepoCardTable.task_id == h.task_id)
        ).all()
        evidence = EvidenceRepository(session).list_by_task(h.task_id)
    assert len(cards) == 1
    card_id = cards[0].id
    ids = {item.id for item in evidence}
    assert "seed-license" in ids
    assert len(evidence) == len(draft.candidate_evidence)
    license_row = next(item for item in evidence if item.locator == "LICENSE")
    assert license_row.id == "seed-license"
    assert card_id in license_row.used_by
    record = h.current_record()
    assert record.card_id == card_id
    assert record.published_collection
    assert record.published_collection == h.candidate.collection_name


@pytest.mark.asyncio
@pytest.mark.parametrize("failpoint", ["failed", "owner_lost", "damaged_candidate"])
async def test_unsafe_boundary_does_not_publish(ingest_harness, failpoint: str) -> None:
    h = ingest_harness
    await h.run_until(failpoint)
    assert h.gateway.call_count == 1
    assert h.card_count() == 0
    assert h.published_repo_count() == 0
    assert h.evidence_count() == 0
    record = h.current_record()
    assert record.card_id is None
    assert record.published_collection is None
    assert record.card_output is not None
    if failpoint == "failed":
        assert record.stages["card"]["status"] == "failed"
        assert record.safe_error_code == "CARD_COMMIT_FAILED"


@pytest.mark.asyncio
async def test_failed_commit_rolls_back_and_resume_reuses_output(ingest_harness) -> None:
    h = ingest_harness
    await h.run_until("failed")
    assert h.gateway.call_count == 1
    assert h.card_count() == 0
    assert h.evidence_count() == 0
    assert h.published_repo_count() == 0
    await h.restart_and_resume()
    assert h.gateway.call_count == 1
    assert h.card_count() == 1
    assert h.published_repo_count() == 1
    assert h.evidence_count() > 0


@pytest.mark.asyncio
async def test_owner_lost_does_not_let_the_old_owner_publish(ingest_harness) -> None:
    h = ingest_harness
    await h.run_until("owner_lost")
    assert h.gateway.call_count == 1
    assert h.card_count() == 0
    with pytest.raises(RepoIngestConflict) as blocked:
        await h.restart_and_resume()
    assert blocked.value.code == "INGEST_STAGE_CONFLICT"
    assert h.gateway.call_count == 1
    assert h.card_count() == 0
    assert h.published_repo_count() == 0


@pytest.mark.asyncio
async def test_damaged_candidate_can_publish_later_without_a_new_call(ingest_harness) -> None:
    h = ingest_harness
    await h.run_until("damaged_candidate")
    assert h.gateway.call_count == 1
    assert h.card_count() == 0
    assert h.published_repo_count() == 0
    await h.restart_and_resume()
    assert h.gateway.call_count == 1
    assert h.card_count() == 1
    assert h.published_repo_count() == 1


@pytest.mark.asyncio
async def test_static_fallback_skips_the_model_when_selected(ingest_harness) -> None:
    h = ingest_harness
    h.static_fallback = True
    await h.restart_and_resume()
    assert h.gateway.call_count == 0
    assert h.card_count() == 1
    assert h.published_repo_count() == 1
    with Session(h.engine) as session:
        row = session.exec(
            select(RepoCardTable).where(RepoCardTable.task_id == h.task_id)
        ).one()
    labels = dict(row.card_data.get("field_labels") or {})
    assert labels.get("risks") == "pending"
    assert row.card_data.get("risks") == []


def _published_labels(h) -> tuple[str, dict]:
    record = h.current_record()
    with Session(h.engine) as session:
        row = session.get(RepoCardTable, record.card_id)
    assert row is not None
    return row.id, dict(row.card_data.get("field_labels") or {})


@pytest.mark.asyncio
async def test_card_infer_invokes_retryable_provider_once(monkeypatch) -> None:
    """A timeout inside repo.card_infer is not resent before needs_review."""
    from mo_api.adapters.model_gateway.gateway import ModelGateway
    from mo_api.adapters.model_gateway.profiles import ProfileStore
    from mo_api.models.model import (
        ModelCapability,
        ModelProfile,
        ModelProfilesConfig,
    )

    profile = ModelProfile(
        id="card-fast",
        provider="fake",
        model_name="card-test",
        api_key_env="MO_CARD_TEST_KEY",
        capabilities=ModelCapability(text=True, json_mode=True),
    )
    store = ProfileStore(
        ModelProfilesConfig(profiles=[profile]),
        roles={
            "fast": "card-fast",
            "thinking": "card-fast",
            "vision": "card-fast",
            "embedding": "card-fast",
        },
    )
    monkeypatch.setenv("MO_CARD_TEST_KEY", "test-key")
    gateway = ModelGateway(store)
    gateway.max_retries = 2
    calls = {"n": 0}

    class Timeout(Exception):
        """Name matches the gateway's retryable timeout classification."""

    async def acompletion(**_kwargs):
        calls["n"] += 1
        raise Timeout("provider timed out")

    monkeypatch.setattr(
        ModelGateway,
        "_import_litellm",
        staticmethod(lambda: type("L", (), {"acompletion": staticmethod(acompletion)})()),
    )
    digest = _plain_digest()
    draft = prepare_repo_card("retry-once", digest)
    with pytest.raises(ModelCallError) as caught:
        await infer_repo_card(draft, digest, gateway)
    assert calls["n"] == 1
    assert caught.value.kind is ModelCallFailureKind.TIMEOUT
    assert caught.value.code == "MODEL_TIMEOUT"


@pytest.mark.asyncio
async def test_static_then_model_publishes_the_paid_card(ingest_harness) -> None:
    h = ingest_harness
    h.static_fallback = True
    await h.restart_and_resume()
    assert h.gateway.call_count == 0
    static_id, static_labels = _published_labels(h)
    assert static_labels["risks"] == "pending"
    assert h.published_repo_count() == 1

    h.static_fallback = False
    await h.restart_and_resume()
    assert h.gateway.call_count == 1
    model_id, model_labels = _published_labels(h)
    assert model_id != static_id
    assert model_labels["project_type"] == "inference"
    assert model_labels["entrypoints"] == "inference"
    assert model_labels["risks"] == "inference"
    assert h.current_record().card_id == model_id
    assert h.published_repo_count() == 1
    assert h.card_count() == 2

    await h.restart_and_resume()
    assert h.gateway.call_count == 1
    assert h.current_record().card_id == model_id
    again_id, again_labels = _published_labels(h)
    assert again_id == model_id
    assert again_labels["risks"] == "inference"


@pytest.mark.asyncio
async def test_model_then_static_publishes_the_pending_card(ingest_harness) -> None:
    h = ingest_harness
    await h.restart_and_resume()
    assert h.gateway.call_count == 1
    model_id, model_labels = _published_labels(h)
    assert model_labels["risks"] == "inference"

    h.static_fallback = True
    await h.restart_and_resume()
    assert h.gateway.call_count == 1
    static_id, static_labels = _published_labels(h)
    assert static_id != model_id
    assert static_labels["risks"] == "pending"
    assert h.current_record().card_id == static_id
    assert h.published_repo_count() == 1

    await h.restart_and_resume()
    assert h.gateway.call_count == 1
    assert h.current_record().card_id == static_id
    again_id, again_labels = _published_labels(h)
    assert again_id == static_id
    assert again_labels["risks"] == "pending"

"""Structured reader-report model stages (PRD F-011, F-012, F-019)."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Callable
from typing import Any

import pytest

from mo_api.adapters.model_gateway.profiles import ModelConfigError
from mo_api.models.model import ModelCapability, ModelProfile
from mo_api.models.reader_report import (
    GlobalEditResult,
    GroundingReview,
    NarrativeParagraph,
    NarrativeSectionDraft,
    PedagogyReview,
    ReaderReportChapterPlan,
    ReaderReportOutline,
    SectionEvidencePacket,
)
from mo_api.models.report_v3 import CANONICAL_SECTION_KEYS
from mo_api.services.reader_report_llm import (
    ReaderReportGlobalEditor,
    ReaderReportGroundingReviewer,
    ReaderReportOutlinePlanner,
    ReaderReportPedagogyReviewer,
    ReaderReportSectionWriter,
    ReaderReportStageError,
)
from mo_api.services.reader_report_prompts import ReaderReportPromptLoader


ROUTE_PROFILE_IDS = {
    "report_outline": "outline-profile",
    "report_section": "section-profile",
    "report_grounding": "grounding-profile",
    "report_pedagogy": "pedagogy-profile",
    "report_editor": "editor-profile",
}


class FakeProfileStore:
    def __init__(
        self,
        *,
        routes: dict[str, str] | None = None,
        profiles: dict[str, ModelProfile] | None = None,
    ) -> None:
        self.default_routes = dict(routes if routes is not None else ROUTE_PROFILE_IDS)
        self._profiles = profiles or {
            profile_id: ModelProfile(
                id=profile_id,
                provider="fake",
                model_name="offline",
                api_key_env="IGNORED_TEST_KEY",
                capabilities=ModelCapability(text=True, json_mode=True),
            )
            for profile_id in ROUTE_PROFILE_IDS.values()
        }

    def by_id(self, profile_id: str) -> ModelProfile | None:
        return self._profiles.get(profile_id)


class AsyncFakeGateway:
    """Offline fake that exercises actual task scheduling and concurrency."""

    def __init__(
        self,
        responder: Callable[[ModelProfile, list[dict[str, Any]], int], str],
        *,
        store: FakeProfileStore | None = None,
        delay: float = 0,
    ) -> None:
        self.store = store or FakeProfileStore()
        self._responder = responder
        self._delay = delay
        self.calls: list[dict[str, Any]] = []
        self.in_flight = 0
        self.maximum_in_flight = 0

    async def complete(
        self,
        profile: ModelProfile,
        messages: list[dict[str, Any]],
        **kwargs: Any,
    ) -> str:
        call_index = len(self.calls)
        self.calls.append(
            {
                "profile_id": profile.id,
                "messages": messages,
                "kwargs": kwargs,
            }
        )
        self.in_flight += 1
        self.maximum_in_flight = max(self.maximum_in_flight, self.in_flight)
        try:
            if self._delay:
                await asyncio.sleep(self._delay)
            return self._responder(profile, messages, call_index)
        finally:
            self.in_flight -= 1


@pytest.fixture
def prompt_loader() -> ReaderReportPromptLoader:
    return ReaderReportPromptLoader()


@pytest.fixture
def outline() -> ReaderReportOutline:
    return ReaderReportOutline(
        title="Reader-ready report",
        audience_level="undergraduate_and_graduate",
        learning_objectives=["Understand the bounded conclusion."],
        prerequisite_concepts=[],
        core_terms=["evidence"],
        central_question="What does the evidence support?",
        argument_thesis="The evidence supports a bounded conclusion.",
        chapter_plans=[
            ReaderReportChapterPlan(
                section_key=key,
                purpose=f"Explain {key}.",
                questions=[f"What is {key}?"],
                concepts=["evidence"],
                allowed_artifact_types=[],
                required_claim_ids=[],
                required_evidence_topics=[],
                planned_examples=[],
                forbidden_overclaims=[],
                required_ideas=["bounded conclusion"],
            )
            for key in CANONICAL_SECTION_KEYS
        ],
        common_misconceptions=[],
        expected_conclusion_status="conditional",
        evidence_gap_summary=[],
        language="en",
    )


@pytest.fixture
def packets() -> dict[str, SectionEvidencePacket]:
    return {
        key: SectionEvidencePacket(
            task_id="task-reader",
            section_key=key,
            research_question="What does the evidence support?",
            scope=["offline fixture"],
            fingerprint=f"sha256:{key}",
        )
        for key in CANONICAL_SECTION_KEYS
    }


def _draft(section_key: str) -> NarrativeSectionDraft:
    return NarrativeSectionDraft(
        section_key=section_key,
        title=section_key.replace("_", " ").title(),
        lead="A bounded lead.",
        paragraphs=[
            NarrativeParagraph(
                anchor=f"{section_key}-p1",
                text="This paragraph stays within the supplied evidence packet.",
            )
        ],
    )


def _section_key_from_messages(messages: list[dict[str, Any]]) -> str:
    user_content = messages[-1]["content"]
    payload_text = user_content.split("<untrusted_source_data>\n", 1)[1].split(
        "\n</untrusted_source_data>", 1
    )[0]
    payload = json.loads(payload_text)
    return payload["section_evidence_packet"]["section_key"]


@pytest.mark.asyncio
async def test_all_five_stages_resolve_logical_routes_and_return_exact_types(
    prompt_loader: ReaderReportPromptLoader,
    outline: ReaderReportOutline,
    packets: dict[str, SectionEvidencePacket],
) -> None:
    grounding = GroundingReview(status="pass", summary="Grounded.")
    pedagogy = PedagogyReview(status="pass", summary="Readable.")
    edited = GlobalEditResult(
        edited_section_drafts=[_draft(key) for key in CANONICAL_SECTION_KEYS],
        change_summary="Smoothed transitions.",
    )

    def respond(profile: ModelProfile, messages: list[dict[str, Any]], _: int) -> str:
        if profile.id == "outline-profile":
            return outline.model_dump_json()
        if profile.id == "section-profile":
            return _draft(_section_key_from_messages(messages)).model_dump_json()
        if profile.id == "grounding-profile":
            return grounding.model_dump_json()
        if profile.id == "pedagogy-profile":
            return pedagogy.model_dump_json()
        if profile.id == "editor-profile":
            return edited.model_dump_json()
        raise AssertionError(f"unexpected profile {profile.id}")

    gateway = AsyncFakeGateway(respond)
    planner = ReaderReportOutlinePlanner(gateway=gateway, prompt_loader=prompt_loader)
    writer = ReaderReportSectionWriter(
        gateway=gateway,
        prompt_loader=prompt_loader,
        max_concurrency=2,
    )
    grounding_reviewer = ReaderReportGroundingReviewer(
        gateway=gateway, prompt_loader=prompt_loader
    )
    pedagogy_reviewer = ReaderReportPedagogyReviewer(
        gateway=gateway, prompt_loader=prompt_loader
    )
    editor = ReaderReportGlobalEditor(gateway=gateway, prompt_loader=prompt_loader)

    planned = await planner.plan({"task_id": "task-reader"}, [])
    written = await writer.write_all(outline, packets)
    grounding_result = await grounding_reviewer.review(
        {"outline": outline, "drafts": list(written.completed.values())}
    )
    pedagogy_result = await pedagogy_reviewer.review(
        {"outline": outline, "drafts": list(written.completed.values())}
    )
    edit_result = await editor.edit(outline, list(written.completed.values()))

    assert type(planned) is ReaderReportOutline
    assert all(type(item) is NarrativeSectionDraft for item in written.completed.values())
    assert type(grounding_result) is GroundingReview
    assert type(pedagogy_result) is PedagogyReview
    assert type(edit_result) is GlobalEditResult
    assert {call["profile_id"] for call in gateway.calls} == set(
        ROUTE_PROFILE_IDS.values()
    )
    assert all(call["kwargs"]["json_mode"] is True for call in gateway.calls)
    assert all(call["kwargs"]["max_tokens"] >= 4096 for call in gateway.calls)


@pytest.mark.asyncio
async def test_fenced_json_is_normalized_before_validation(
    prompt_loader: ReaderReportPromptLoader,
    outline: ReaderReportOutline,
) -> None:
    gateway = AsyncFakeGateway(
        lambda *_: f"```json\r\n{outline.model_dump_json()}\r\n```"
    )

    result = await ReaderReportOutlinePlanner(
        gateway=gateway, prompt_loader=prompt_loader
    ).plan({}, [])

    assert result == outline
    assert len(gateway.calls) == 1


@pytest.mark.asyncio
async def test_syntax_error_gets_only_one_bounded_repair_attempt(
    prompt_loader: ReaderReportPromptLoader,
    outline: ReaderReportOutline,
) -> None:
    responses = iter([outline.model_dump_json()[:-1], outline.model_dump_json()])
    gateway = AsyncFakeGateway(lambda *_: next(responses))

    result = await ReaderReportOutlinePlanner(
        gateway=gateway, prompt_loader=prompt_loader
    ).plan({}, [])

    assert result == outline
    assert len(gateway.calls) == 2
    repair_messages = gateway.calls[1]["messages"]
    assert "syntax only" in repair_messages[0]["content"].lower()
    assert "must not add" in repair_messages[0]["content"].lower()


@pytest.mark.asyncio
async def test_second_syntax_error_returns_bounded_failure(
    prompt_loader: ReaderReportPromptLoader,
) -> None:
    gateway = AsyncFakeGateway(lambda *_: '{"title":')

    with pytest.raises(ReaderReportStageError, match="valid JSON") as captured:
        await ReaderReportOutlinePlanner(
            gateway=gateway, prompt_loader=prompt_loader
        ).plan({}, [])

    assert len(gateway.calls) == 2
    public_error = str(captured.value)
    assert len(public_error) <= 1000
    assert "title" not in public_error
    assert "traceback" not in public_error.lower()


@pytest.mark.asyncio
async def test_syntax_repair_cannot_change_semantic_values(
    prompt_loader: ReaderReportPromptLoader,
    outline: ReaderReportOutline,
) -> None:
    changed = outline.model_copy(
        update={"argument_thesis": "Invented semantic content."}
    )
    responses = iter([outline.model_dump_json()[:-1], changed.model_dump_json()])
    gateway = AsyncFakeGateway(lambda *_: next(responses))

    with pytest.raises(ReaderReportStageError, match="semantic content"):
        await ReaderReportOutlinePlanner(
            gateway=gateway, prompt_loader=prompt_loader
        ).plan({}, [])

    assert len(gateway.calls) == 2


@pytest.mark.parametrize("mutation", ["delete_optional_item", "reorder_items"])
@pytest.mark.asyncio
async def test_syntax_repair_requires_exact_semantic_sequence(
    prompt_loader: ReaderReportPromptLoader,
    outline: ReaderReportOutline,
    mutation: str,
) -> None:
    original = outline.model_copy(
        update={
            "learning_objectives": ["first objective", "second objective"],
            "common_misconceptions": ["first misconception", "second misconception"],
        }
    )
    if mutation == "delete_optional_item":
        repaired = original.model_copy(
            update={"common_misconceptions": ["first misconception"]}
        )
    else:
        repaired = original.model_copy(
            update={"learning_objectives": ["second objective", "first objective"]}
        )
    responses = iter([original.model_dump_json()[:-1], repaired.model_dump_json()])
    gateway = AsyncFakeGateway(lambda *_: next(responses))

    with pytest.raises(ReaderReportStageError, match="semantic content"):
        await ReaderReportOutlinePlanner(
            gateway=gateway, prompt_loader=prompt_loader
        ).plan({}, [])

    assert len(gateway.calls) == 2


@pytest.mark.asyncio
async def test_semantic_validation_failure_is_not_repaired(
    prompt_loader: ReaderReportPromptLoader,
) -> None:
    gateway = AsyncFakeGateway(lambda *_: json.dumps({"title": "Missing fields"}))

    with pytest.raises(ReaderReportStageError, match="schema"):
        await ReaderReportOutlinePlanner(
            gateway=gateway, prompt_loader=prompt_loader
        ).plan({}, [])

    assert len(gateway.calls) == 1


@pytest.mark.parametrize(
    ("routes", "profiles", "match"),
    [
        ({}, None, "configure logical route 'report_outline'"),
        (
            {"report_outline": "missing-profile"},
            {},
            "unknown profile",
        ),
        (
            {"report_outline": "outline-profile"},
            {
                "outline-profile": ModelProfile(
                    id="outline-profile",
                    provider="fake",
                    model_name="offline",
                    api_key_env="IGNORED_TEST_KEY",
                    capabilities=ModelCapability(text=True, json_mode=False),
                )
            },
            "json_mode",
        ),
    ],
)
@pytest.mark.asyncio
async def test_route_profile_and_capability_errors_are_actionable(
    prompt_loader: ReaderReportPromptLoader,
    routes: dict[str, str],
    profiles: dict[str, ModelProfile] | None,
    match: str,
) -> None:
    gateway = AsyncFakeGateway(
        lambda *_: "{}",
        store=FakeProfileStore(routes=routes, profiles=profiles),
    )

    with pytest.raises(ModelConfigError, match=match):
        await ReaderReportOutlinePlanner(
            gateway=gateway, prompt_loader=prompt_loader
        ).plan({}, [])

    assert gateway.calls == []


@pytest.mark.asyncio
async def test_prompt_loader_failure_is_bounded_and_does_not_leak_path(
    outline: ReaderReportOutline,
) -> None:
    class FailingPromptLoader(ReaderReportPromptLoader):
        def load(self, name: str):
            raise FileNotFoundError(
                f"D:\\private\\prompts\\{name}.v1.md token=secret"
            )

    gateway = AsyncFakeGateway(lambda *_: outline.model_dump_json())
    planner = ReaderReportOutlinePlanner(
        gateway=gateway,
        prompt_loader=FailingPromptLoader(),
    )

    with pytest.raises(ReaderReportStageError, match="prompt") as captured:
        await planner.plan({}, [])

    public_error = str(captured.value).lower()
    assert len(public_error) <= 1000
    assert "private" not in public_error
    assert "secret" not in public_error
    assert "outline.v1.md" not in public_error
    assert gateway.calls == []


@pytest.mark.asyncio
async def test_section_writer_bounds_real_async_concurrency_and_canonicalizes_keys(
    prompt_loader: ReaderReportPromptLoader,
    outline: ReaderReportOutline,
    packets: dict[str, SectionEvidencePacket],
) -> None:
    reversed_packets = dict(reversed(list(packets.items())))
    gateway = AsyncFakeGateway(
        lambda _profile, messages, _index: _draft(
            _section_key_from_messages(messages)
        ).model_dump_json(),
        delay=0.01,
    )
    writer = ReaderReportSectionWriter(
        gateway=gateway,
        prompt_loader=prompt_loader,
        max_concurrency=2,
    )

    result = await writer.write_all(outline, reversed_packets)

    assert gateway.maximum_in_flight == 2
    assert list(result.completed) == list(CANONICAL_SECTION_KEYS)
    assert result.failed == {}
    assert result.retry_section_keys == []


@pytest.mark.asyncio
async def test_section_writer_preserves_successes_and_retries_only_failed_or_missing(
    prompt_loader: ReaderReportPromptLoader,
    outline: ReaderReportOutline,
    packets: dict[str, SectionEvidencePacket],
) -> None:
    failed_key = "method_comparison"
    missing_key = "experiment_plan"
    partial_packets = {
        key: packet for key, packet in packets.items() if key != missing_key
    }

    def respond(
        _profile: ModelProfile, messages: list[dict[str, Any]], _index: int
    ) -> str:
        key = _section_key_from_messages(messages)
        if key == failed_key:
            raise RuntimeError(
                "provider diagnostic token=secret D:\\private\\prompt.txt prompt payload"
            )
        return _draft(key).model_dump_json()

    writer = ReaderReportSectionWriter(
        gateway=AsyncFakeGateway(respond),
        prompt_loader=prompt_loader,
        max_concurrency=3,
    )

    result = await writer.write_all(outline, partial_packets)

    expected_completed = [
        key
        for key in CANONICAL_SECTION_KEYS
        if key not in {failed_key, missing_key}
    ]
    assert list(result.completed) == expected_completed
    assert list(result.failed) == [failed_key, missing_key]
    assert result.retry_section_keys == [failed_key, missing_key]
    assert all(len(summary) <= 1000 for summary in result.failed.values())
    combined_errors = " ".join(result.failed.values()).lower()
    assert "secret" not in combined_errors
    assert "private" not in combined_errors
    assert "prompt payload" not in combined_errors
    assert "traceback" not in combined_errors

"""Typed ModelGateway stages for reader-ready report generation."""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Mapping
from dataclasses import replace
import json
import re
from typing import Any, TypeVar

from pydantic import BaseModel, ValidationError, model_validator

from ..adapters.model_gateway.gateway import ModelGateway
from ..adapters.model_gateway.profiles import ModelConfigError
from ..models.model import ModelProfile
from ..models.reader_report import (
    GlobalEditResult,
    GroundingReview,
    NarrativeSectionDraft,
    PedagogyReview,
    ReaderReportOutline,
    SectionEvidencePacket,
)
from ..models.report_v3 import CANONICAL_SECTION_KEYS, CanonicalSectionKey
from ..models.research_generation import sanitize_generation_error_summary
from .reader_report_prompts import (
    PromptRequest,
    ReaderReportPromptLoader,
    build_editor_messages,
    build_outline_messages,
    build_review_messages,
    build_section_messages,
)


_OutputModel = TypeVar("_OutputModel", bound=BaseModel)
_STAGE_MAX_TOKENS = 8192
_FENCED_JSON = re.compile(
    r"\A\s*```(?:json)?\s*(?P<body>.*?)\s*```\s*\Z",
    flags=re.IGNORECASE | re.DOTALL,
)
_JSON_TOKEN = re.compile(
    r'"(?:\\.|[^"\\])*"'
    r"|-?(?:0|[1-9]\d*)(?:\.\d+)?(?:[eE][+-]?\d+)?"
    r"|\b(?:true|false|null)\b"
)
_REPAIR_SYSTEM_MESSAGE = (
    "Repair JSON syntax only and return only the repaired JSON. Preserve every "
    "field, scalar value, list item, claim, and evidence reference from the input. "
    "You MUST NOT add, remove, rename, infer, or reorder semantic content. If the "
    "input lacks a required semantic field, you must not add it."
)


class ReaderReportStageError(RuntimeError):
    """A bounded reader-report stage failure safe for returned/stored summaries."""

    def __init__(self, summary: str) -> None:
        super().__init__(sanitize_generation_error_summary(summary))


class SectionWriteBatchResult(BaseModel):
    completed: dict[CanonicalSectionKey, NarrativeSectionDraft]
    failed: dict[CanonicalSectionKey, str]

    @model_validator(mode="after")
    def _canonical_key_order(self) -> "SectionWriteBatchResult":
        self.completed = {
            key: self.completed[key]
            for key in CANONICAL_SECTION_KEYS
            if key in self.completed
        }
        self.failed = {
            key: self.failed[key] for key in CANONICAL_SECTION_KEYS if key in self.failed
        }
        return self

    @property
    def retry_section_keys(self) -> list[CanonicalSectionKey]:
        return list(self.failed)


def _resolved_request(
    request: PromptRequest,
    *,
    prompt_name: str,
    prompt_loader: ReaderReportPromptLoader,
) -> PromptRequest:
    """Apply the injected prompt loader while retaining the builder's route/data."""

    prompt = prompt_loader.load(prompt_name)
    messages = [dict(message) for message in request.messages]
    messages[0]["content"] = prompt.content
    return replace(request, messages=messages, prompt_version=prompt.version)


def _normalize_json_text(raw: str) -> str:
    fenced = _FENCED_JSON.fullmatch(raw)
    return fenced.group("body").strip() if fenced else raw.strip()


def _semantic_token_stream(raw: str) -> list[tuple[str, str]]:
    tokens: list[tuple[str, str]] = []
    for match in _JSON_TOKEN.finditer(raw):
        value = json.loads(match.group(0))
        tokens.append((type(value).__name__, repr(value)))
    return tokens


def _validate_syntax_only_repair(original: str, repaired: Any) -> None:
    """Reject repairs that introduce or change semantic JSON content."""

    original_tokens = _semantic_token_stream(original)
    repaired_json = json.dumps(
        repaired,
        ensure_ascii=False,
        separators=(",", ":"),
    )
    if _semantic_token_stream(repaired_json) != original_tokens:
        raise ReaderReportStageError(
            "Reader-report syntax repair introduced or changed semantic content and "
            "was rejected; retry the stage."
        )


class _ReaderReportStageClient:
    def __init__(
        self,
        *,
        gateway: ModelGateway,
        prompt_loader: ReaderReportPromptLoader | None = None,
    ) -> None:
        self._gateway = gateway
        self._prompt_loader = prompt_loader or ReaderReportPromptLoader()

    def _build_request(
        self,
        factory: Callable[[], PromptRequest],
        *,
        prompt_name: str,
    ) -> PromptRequest:
        try:
            request = factory()
            return _resolved_request(
                request,
                prompt_name=prompt_name,
                prompt_loader=self._prompt_loader,
            )
        except Exception:
            raise ReaderReportStageError(
                "Reader-report prompt could not be prepared; restore the packaged "
                "prompt configuration and retry the stage."
            ) from None

    def _resolve_profile(self, logical_route: str) -> ModelProfile:
        profile_id = self._gateway.store.default_routes.get(logical_route)
        if not profile_id:
            raise ModelConfigError(
                "reader-report stage cannot run: configure logical route "
                f"'{logical_route}' in model_profiles.json"
            )
        profile = self._gateway.store.by_id(profile_id)
        if profile is None:
            raise ModelConfigError(
                f"reader-report logical route '{logical_route}' references an unknown "
                "profile; update model_profiles.json"
            )
        if not profile.capabilities.text or not profile.capabilities.json_mode:
            raise ModelConfigError(
                f"reader-report logical route '{logical_route}' requires a profile "
                "with text and json_mode capabilities; update model_profiles.json"
            )
        return profile

    async def _complete_structured(
        self,
        request: PromptRequest,
        output_type: type[_OutputModel],
        *,
        profile: ModelProfile | None = None,
    ) -> _OutputModel:
        selected_profile = profile or self._resolve_profile(request.logical_route)
        try:
            raw = await self._gateway.complete(
                selected_profile,
                request.messages,
                json_mode=True,
                max_tokens=_STAGE_MAX_TOKENS,
            )
        except ModelConfigError:
            raise
        except Exception:
            raise ReaderReportStageError(
                "Reader-report model call failed; retry the stage or check model "
                "availability."
            ) from None

        normalized = _normalize_json_text(raw)
        try:
            payload = json.loads(normalized)
        except json.JSONDecodeError:
            payload = await self._repair_json_syntax(
                profile=selected_profile,
                malformed_json=normalized,
            )

        try:
            return output_type.model_validate(payload)
        except ValidationError:
            raise ReaderReportStageError(
                "Reader-report output does not match the required schema; retry the "
                "stage without inventing missing fields."
            ) from None

    async def _repair_json_syntax(
        self,
        *,
        profile: ModelProfile,
        malformed_json: str,
    ) -> Any:
        messages = [
            {"role": "system", "content": _REPAIR_SYSTEM_MESSAGE},
            {
                "role": "user",
                "content": json.dumps(
                    {"malformed_json": malformed_json},
                    ensure_ascii=False,
                    separators=(",", ":"),
                ),
            },
        ]
        try:
            repaired_raw = await self._gateway.complete(
                profile,
                messages,
                json_mode=True,
                max_tokens=_STAGE_MAX_TOKENS,
            )
        except ModelConfigError:
            raise
        except Exception:
            raise ReaderReportStageError(
                "Reader-report JSON syntax repair failed; retry the stage."
            ) from None

        try:
            repaired = json.loads(_normalize_json_text(repaired_raw))
        except json.JSONDecodeError:
            raise ReaderReportStageError(
                "Reader-report stage did not return valid JSON after one syntax-only "
                "repair attempt; retry the stage."
            ) from None
        _validate_syntax_only_repair(malformed_json, repaired)
        return repaired


class ReaderReportOutlinePlanner(_ReaderReportStageClient):
    async def plan(self, context: Any, artifact_summaries: Any) -> ReaderReportOutline:
        request = self._build_request(
            lambda: build_outline_messages(context, artifact_summaries),
            prompt_name="outline",
        )
        return await self._complete_structured(request, ReaderReportOutline)


class ReaderReportSectionWriter(_ReaderReportStageClient):
    def __init__(
        self,
        *,
        gateway: ModelGateway,
        prompt_loader: ReaderReportPromptLoader | None = None,
        max_concurrency: int = 3,
    ) -> None:
        super().__init__(gateway=gateway, prompt_loader=prompt_loader)
        if max_concurrency < 1:
            raise ValueError("max_concurrency must be at least 1")
        self._max_concurrency = max_concurrency

    async def write_all(
        self,
        outline: ReaderReportOutline,
        packets: Mapping[CanonicalSectionKey, SectionEvidencePacket],
    ) -> SectionWriteBatchResult:
        profile = self._resolve_profile("report_section")
        semaphore = asyncio.Semaphore(self._max_concurrency)

        async def write_one(
            key: CanonicalSectionKey,
            packet: SectionEvidencePacket,
        ) -> tuple[CanonicalSectionKey, NarrativeSectionDraft | None, str | None]:
            try:
                request = self._build_request(
                    lambda: build_section_messages(outline, packet),
                    prompt_name="section",
                )
                async with semaphore:
                    draft = await self._complete_structured(
                        request,
                        NarrativeSectionDraft,
                        profile=profile,
                    )
                if draft.section_key != key:
                    raise ReaderReportStageError(
                        "Reader-report section output used the wrong canonical section "
                        "key; retry this section."
                    )
                return key, draft, None
            except ModelConfigError:
                raise
            except ReaderReportStageError as exc:
                return key, None, sanitize_generation_error_summary(str(exc))
            except Exception:
                return (
                    key,
                    None,
                    sanitize_generation_error_summary(
                        "Reader-report section generation failed; retry this section."
                    ),
                )

        expected_keys = [plan.section_key for plan in outline.chapter_plans]
        tasks = [
            asyncio.create_task(write_one(key, packets[key]))
            for key in expected_keys
            if key in packets
        ]
        outcomes = await asyncio.gather(*tasks)
        outcome_by_key = {key: (draft, error) for key, draft, error in outcomes}

        completed: dict[CanonicalSectionKey, NarrativeSectionDraft] = {}
        failed: dict[CanonicalSectionKey, str] = {}
        for key in expected_keys:
            if key not in packets:
                failed[key] = sanitize_generation_error_summary(
                    "Section evidence packet is missing; rebuild the packet and retry "
                    "this section."
                )
                continue
            draft, error = outcome_by_key[key]
            if draft is not None:
                completed[key] = draft
            else:
                failed[key] = error or sanitize_generation_error_summary(
                    "Reader-report section generation failed; retry this section."
                )

        return SectionWriteBatchResult(completed=completed, failed=failed)


class ReaderReportGroundingReviewer(_ReaderReportStageClient):
    async def review(self, payload: Any) -> GroundingReview:
        request = self._build_request(
            lambda: build_review_messages("grounding", payload),
            prompt_name="grounding",
        )
        return await self._complete_structured(request, GroundingReview)


class ReaderReportPedagogyReviewer(_ReaderReportStageClient):
    async def review(self, payload: Any) -> PedagogyReview:
        request = self._build_request(
            lambda: build_review_messages("pedagogy", payload),
            prompt_name="pedagogy",
        )
        return await self._complete_structured(request, PedagogyReview)


class ReaderReportGlobalEditor(_ReaderReportStageClient):
    async def edit(
        self,
        outline: ReaderReportOutline,
        drafts: list[NarrativeSectionDraft],
    ) -> GlobalEditResult:
        request = self._build_request(
            lambda: build_editor_messages(outline, drafts),
            prompt_name="editor",
        )
        return await self._complete_structured(request, GlobalEditResult)

"""User-facing copy guards: internal codes are scrubbed, same-named tasks get distinctions."""

from __future__ import annotations

from mo_api.agents.runtime import scrub_internal_codes
from mo_api.services.notebook_service import _goal_difference


def test_scrub_internal_codes_maps_status_and_error_codes_to_chinese() -> None:
    text = "改写返回 GENERATION_NEEDS_REVIEW，任务状态 `REPORT_DRAFT`，冲突 VERSION_CONFLICT。"
    out = scrub_internal_codes(text)
    assert "GENERATION_NEEDS_REVIEW" not in out
    assert "REPORT_DRAFT" not in out
    assert "VERSION_CONFLICT" not in out
    assert "上一次生成未完成" in out and "报告草稿" in out


def test_scrub_internal_codes_keeps_code_identifiers() -> None:
    text = "看 `MAX_UPLOAD_BYTES` 和 CUDA_VISIBLE_DEVICES 的用法"
    assert scrub_internal_codes(text) == text


def test_goal_difference_returns_the_divergent_tail() -> None:
    a = "对比 hnswlib 与 faiss 的召回与延迟取舍，聚焦构图参数"
    b = "对比 hnswlib 与 faiss 的召回与延迟取舍，聚焦内存占用"
    assert _goal_difference(a, [b]) == "…构图参数"
    assert _goal_difference(a, [a]) is None

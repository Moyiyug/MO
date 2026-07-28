from __future__ import annotations

from datetime import datetime, timezone
from unittest.mock import AsyncMock

import pytest

from mo_api.models.report_v3 import ReportSnapshot, ReportSnapshotProvenance, ReportSnapshotStatus
from mo_api.workflows.nodes import report_writer as report_writer_module


@pytest.mark.asyncio
async def test_report_writer_returns_snapshot_identity(monkeypatch, engine):
    snapshot = ReportSnapshot(
        id="snapshot-1", task_id="t1", version=1, report_template="method_selection",
        artifact_references=[], sections=[], markdown="", status=ReportSnapshotStatus.DRAFT,
        provenance=ReportSnapshotProvenance(renderer_name="v3", renderer_version="1", source_fingerprint="sha256:x"),
        created_at=datetime.now(timezone.utc),
    )
    monkeypatch.setattr(report_writer_module, "get_context", lambda task_id: object())
    monkeypatch.setattr(report_writer_module, "maybe_skip_node", AsyncMock(return_value=False))
    monkeypatch.setattr(report_writer_module, "publish_node_event", AsyncMock())
    monkeypatch.setattr(report_writer_module.db, "get_engine", lambda: engine)
    generate = AsyncMock(return_value=snapshot)
    monkeypatch.setattr(
        report_writer_module.ResearchReportOrchestrationService,
        "generate_for_workflow",
        generate,
    )
    result = await report_writer_module.report_writer({"task_id": "t1"})
    assert result == {"report_id": "snapshot-1", "report_snapshot_id": "snapshot-1"}
    generate.assert_awaited_once_with("t1")
    running_event = report_writer_module.publish_node_event.await_args
    assert "结构化科研产物" in running_event.kwargs["input_summary"]
    assert running_event.kwargs["logs"] == ["reader-ready report_writer started"]


@pytest.mark.asyncio
async def test_report_writer_propagates_generation_failure(monkeypatch, engine):
    monkeypatch.setattr(report_writer_module, "get_context", lambda task_id: object())
    monkeypatch.setattr(report_writer_module, "maybe_skip_node", AsyncMock(return_value=False))
    monkeypatch.setattr(report_writer_module, "publish_node_event", AsyncMock())
    monkeypatch.setattr(report_writer_module.db, "get_engine", lambda: engine)
    monkeypatch.setattr(
        report_writer_module.ResearchReportOrchestrationService,
        "generate_for_workflow",
        AsyncMock(side_effect=RuntimeError("quality pipeline failed")),
    )
    with pytest.raises(RuntimeError, match="quality pipeline failed"):
        await report_writer_module.report_writer({"task_id": "t1"})


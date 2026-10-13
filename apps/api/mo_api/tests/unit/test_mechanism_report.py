"""Mechanism report alignment. Rendering and the slot pipeline come in later commits."""

from datetime import datetime, timezone

from mo_api.models.mechanism import (
    CodeLocation,
    MechanismPath,
    MechanismStep,
    RepoMechanism,
)
from mo_api.models.report_v3 import (
    ReportSnapshot,
    ReportSnapshotProvenance,
    ReportSnapshotStatus,
)
from mo_api.models.research_artifact import ArtifactType
from mo_api.services.mechanism.align import align_phases


def _step(step_id: str, order: int, phase: str = "build") -> MechanismStep:
    return MechanismStep(
        step_id=step_id,
        order=order,
        phase=phase,  # type: ignore[arg-type]
        title="决定层数",
        what="这一步完成当前函数的工作。",
        why="因为要先完成这一步",
        locations=[
            CodeLocation(path="hnswlib/hnswalg.h", start_line=order, end_line=order, language="cpp")
        ],
        status="confirmed",
    )


def _repo(name: str, kind: str, steps: list[MechanismStep], phase: str = "build") -> RepoMechanism:
    return RepoMechanism(
        source_uri=f"https://example.com/{name}",
        repo_name=name,
        binding_kind=kind,  # type: ignore[arg-type]
        paths=[
            MechanismPath(
                path_id=phase,
                phase=phase,  # type: ignore[arg-type]
                title="建索引",
                entry=CodeLocation(path="hnswlib/hnswalg.h", start_line=1, end_line=1, language="cpp"),
                steps=steps,
            )
        ],
    )


def test_align_pairs_by_relative_position():
    left = _repo("hnswlib", "pybind11", [_step(f"L{i}", i) for i in (1, 2, 3, 4)])
    right = _repo("faiss", "swig", [_step(f"R{i}", i) for i in (1, 2)])
    rows = align_phases([left, right])
    assert [(row.phase, row.step_pairs) for row in rows] == [
        (
            "build",
            [("L1", "R1"), ("L2", None), ("L3", "R2"), ("L4", None)],
        )
    ]
    assert rows[0].note == "实现语言/绑定方式不同，步骤粒度可能不一致"
    same = align_phases([left, _repo("faiss", "pybind11", [_step("R1", 1)])])
    assert same[0].note is None


def test_align_single_repo():
    rows = align_phases([_repo("hnswlib", "pybind11", [_step("a", 1), _step("b", 2)])])
    assert len(rows) == 1
    assert rows[0].step_pairs == [("a", None), ("b", None)]
    assert rows[0].note is None


def test_snapshot_old_payload_still_loads():
    payload = {
        "id": "s",
        "task_id": "t",
        "version": 1,
        "report_template": "method_selection",
        "artifact_references": [
            {"artifact_type": ArtifactType.RESEARCH_BRIEF.value, "artifact_id": "a1", "version": 1}
        ],
        "sections": [],
        "markdown": "# Report",
        "status": ReportSnapshotStatus.DRAFT.value,
        "provenance": {
            "renderer_name": "v3",
            "renderer_version": "1",
            "source_fingerprint": "sha256:x",
        },
        "created_at": datetime(2026, 10, 13, tzinfo=timezone.utc).isoformat(),
    }
    snapshot = ReportSnapshot.model_validate(payload)
    assert snapshot.mechanism is None
    assert snapshot.provenance == ReportSnapshotProvenance(
        renderer_name="v3", renderer_version="1", source_fingerprint="sha256:x"
    )
    round_trip = ReportSnapshot.model_validate(snapshot.model_dump(mode="json"))
    assert round_trip.mechanism is None

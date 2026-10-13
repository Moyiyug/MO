"""Mechanism report alignment. Rendering and the slot pipeline come in later commits."""

from datetime import datetime, timezone

from mo_api.models.mechanism import (
    CodeLocation,
    MechanismEdge,
    MechanismExplainer,
    MechanismPath,
    MechanismStep,
    PhaseAlignment,
    RepoMechanism,
    UncoveredItem,
)
from mo_api.models.report_v3 import (
    ReportSnapshot,
    ReportSnapshotProvenance,
    ReportSnapshotStatus,
)
from mo_api.models.research_artifact import ArtifactType
from mo_api.services.mechanism.align import align_phases
from mo_api.services.mechanism_render import _mermaid_for_path, render_mechanism_markdown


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


def _explainer(*repos: RepoMechanism, alignments: list[PhaseAlignment] | None = None) -> MechanismExplainer:
    return MechanismExplainer(repos=list(repos), alignments=alignments or [])


def test_render_none_when_all_skipped():
    text = render_mechanism_markdown(
        _explainer(
            _repo("hnswlib", "pybind11", [],).model_copy(update={"status": "skipped"}),
            _repo("faiss", "swig", []).model_copy(update={"status": "failed", "skip_reason": "RuntimeError"}),
        ),
        safe=lambda value: value,
    )
    assert text is None


def test_render_contains_locations():
    confirmed = _step("build-1", 1)
    guessed = _step("build-2", 2).model_copy(update={"status": "unconfirmed", "title": "按名称推断"})
    templated = _step("build-3", 3).model_copy(update={"status": "template", "why": "英文原因不应该出现"})
    repo = _repo("hnswlib", "pybind11", [confirmed, guessed, templated])
    repo.paths[0].uncovered.append(UncoveredItem(what="保存索引", reason="cap_files", hint=None))
    repo = repo.model_copy(update={"one_line": "先建索引再查询近邻"})
    text = render_mechanism_markdown(_explainer(repo), safe=lambda value: value)
    assert text is not None
    assert "hnswlib/hnswalg.h:L" in text
    assert "（未确认）" in text
    assert "英文原因不应该出现" not in text
    assert "| — |" in text
    assert "未覆盖（1 项）" in text
    assert "超出文件上限" in text
    assert "```mermaid" not in text
    assert "## 它内部怎么运作" in text


def test_render_calls_figure_hook():
    build = _repo("hnswlib", "pybind11", [_step("b", 1, "build")])
    query_step = _step("q", 1, "query")
    query = build.model_copy(
        update={
            "paths": [
                *build.paths,
                MechanismPath(
                    path_id="query",
                    phase="query",
                    title="查询",
                    entry=CodeLocation(path="hnswlib/hnswalg.h", start_line=1, end_line=1, language="cpp"),
                    steps=[query_step],
                ),
            ]
        }
    )
    seen: list[str] = []

    def hook(phase: str) -> str:
        seen.append(phase)
        return f"FIG:{phase}"

    text = render_mechanism_markdown(
        _explainer(query, alignments=[PhaseAlignment(phase="query", step_pairs=[]), PhaseAlignment(phase="build", step_pairs=[])]),
        safe=lambda value: value,
        figure_md=hook,
    )
    assert text is not None
    assert seen == ["query", "build"]
    intro = text.index("标出代码位置")
    first_fig = text.index("FIG:query")
    second_fig = text.index("FIG:build")
    repo = text.index("### hnswlib")
    assert intro < first_fig < second_fig < repo


def test_mermaid_labels_escaped():
    step = _step("s", 1).model_copy(update={"title": 'say "hi" [a] {b} <c> | and then more words'})
    path = MechanismPath(
        path_id="build",
        phase="build",
        title="建索引",
        entry=CodeLocation(path="hnswlib/hnswalg.h", start_line=1, end_line=1, language="cpp"),
        steps=[step],
        edges=[MechanismEdge(source="s", target="s", kind="loop")],
    )
    text = _mermaid_for_path(path)
    assert 's1["' in text
    label = text.split('["', 1)[1].split('"]', 1)[0]
    assert len(label) <= 20
    assert not any(char in label for char in '"[]{}<>|')
    assert "s1 --> s1" in text

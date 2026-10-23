"""Mechanism report alignment. Rendering and the slot pipeline come in later commits."""

from datetime import datetime, timezone

import pytest
from sqlmodel import SQLModel, create_engine

from mo_api.config import get_settings
from mo_api.models.mechanism import (
    CodeLocation,
    Coverage,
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
from mo_api.tests.unit.test_slot_pipeline import SlotStages, _run


@pytest.fixture(autouse=True)
def _keep_all_chapters(monkeypatch):
    """These fixtures carry one fact per chapter; folding thin chapters (P1) is covered in
    test_slot_report, so keep all eight chapters here to exercise the per-chapter paths."""
    monkeypatch.setattr("mo_api.services.slot_report.fold_thin_chapters", lambda plan: [])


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


def _pin_slot(monkeypatch, *, enabled: bool):
    settings = get_settings()
    monkeypatch.setattr(settings, "report_flow", "slot")
    monkeypatch.setattr(settings, "report_slot_verbalize", "llm")
    monkeypatch.setattr(settings, "report_slot_max_calls", 14)
    monkeypatch.setattr(settings, "report_reader_contract_mode", "legacy")
    monkeypatch.setattr(settings, "mechanism_explainer", enabled)
    return settings


def _shown_repo() -> RepoMechanism:
    return _repo("hnswlib", "pybind11", [_step("build-1", 1)]).model_copy(
        update={"one_line": "先建索引再查询近邻", "coverage": Coverage(llm_calls=3)}
    )


def _engine(path):
    eng = create_engine(f"sqlite:///{path}", connect_args={"check_same_thread": False})
    SQLModel.metadata.create_all(eng)
    return eng


@pytest.mark.asyncio
async def test_slot_pipeline_unchanged_when_disabled(engine, monkeypatch):
    _pin_slot(monkeypatch, enabled=False)
    seen: list[tuple] = []

    def _list(self, task_id, plan_version):
        seen.append((task_id, plan_version))
        return [_shown_repo()]

    monkeypatch.setattr(
        "mo_api.storage.mechanism_repository.MechanismRepository.list_for_task",
        _list,
    )
    stages = SlotStages(misbehave=False, language="zh", engine=engine)
    snapshot = await _run(engine, stages)
    assert seen == []
    assert snapshot.mechanism is None
    assert "它内部怎么运作" not in snapshot.markdown
    assert "mechanism_calls" not in (snapshot.provenance.usage_summary or {})


@pytest.mark.asyncio
async def test_slot_pipeline_includes_mechanism_when_enabled(engine, tmp_path, monkeypatch):
    _pin_slot(monkeypatch, enabled=True)
    seen: list[tuple] = []

    def _list(self, task_id, plan_version):
        seen.append((task_id, plan_version))
        return [_shown_repo()]

    monkeypatch.setattr(
        "mo_api.storage.mechanism_repository.MechanismRepository.list_for_task",
        _list,
    )
    stages = SlotStages(misbehave=False, language="zh", engine=engine)
    snapshot = await _run(engine, stages)
    assert seen
    assert snapshot.mechanism is not None
    assert snapshot.mechanism.repos[0].repo_name == "hnswlib"
    assert snapshot.provenance.usage_summary["mechanism_calls"] == 3
    chapter_3 = snapshot.markdown.index("## 3.")
    chapter_4 = snapshot.markdown.index("## 4.")
    heading = snapshot.markdown.index("它内部怎么运作")
    assert chapter_3 < heading < chapter_4

    other = _engine(tmp_path / "slot-off.db")
    try:
        monkeypatch.setattr(get_settings(), "mechanism_explainer", False)
        before = len(seen)
        stages_off = SlotStages(misbehave=False, language="zh", engine=other)
        off = await _run(other, stages_off)
    finally:
        other.dispose()
    assert len(seen) == before
    assert off.mechanism is None
    assert stages.call_counts == stages_off.call_counts
    assert snapshot.provenance.usage_summary["paid_calls"] == off.provenance.usage_summary["paid_calls"]


def test_refresh_figures_swaps_stale_svg_in_order():
    import base64

    from mo_api.services import mechanism_render as mr

    class Fig:
        def __init__(self, svg):
            self.svg = svg
            self.layout = type("L", (), {"number": "图 4-1", "caption": "新图"})()

    stale = base64.b64encode(b"<svg>old</svg>").decode()
    md = f"intro\n\n![图 4-1 旧](data:image/svg+xml;base64,{stale})\n\n*图 4-1　旧。x*\n\ntail"
    out = mr.refresh_figures(md, [Fig("<svg>new</svg>")])
    assert base64.b64encode(b"<svg>new</svg>").decode() in out and stale not in out
    assert out.startswith("intro") and out.endswith("tail")
    assert mr.refresh_figures(md, []) == md

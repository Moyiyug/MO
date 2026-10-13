"""Fixed-grid mechanism figures and their deterministic SVG."""

from __future__ import annotations

import base64
import os
import re
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path

import pytest

from mo_api.config import Settings, get_settings

from mo_api.models.mechanism import (
    CodeLocation,
    MechanismEdge,
    MechanismExplainer,
    MechanismPath,
    MechanismStep,
    PhaseAlignment,
    RepoMechanism,
)
from mo_api.models.report_v3 import ReportSnapshot, ReportSnapshotProvenance, ReportSnapshotStatus
from mo_api.models.research_artifact import ArtifactType
from mo_api.services.mechanism.figure_layout import (
    ASCII_PX,
    BOX_PAD_Y,
    COL_GAP,
    COL_W,
    COL_W_SINGLE,
    FONT_PX,
    GUTTER,
    HEADER_H,
    LINE_H,
    LOOP_LANE,
    MAX_ROWS,
    PAD,
    ROW_GAP,
    SPACE_PX,
    build_figures,
    content_max_width,
    layout_figure,
    text_width,
    wrap,
)
from mo_api.services.mechanism.figure_svg import render_svg
from mo_api.services.mechanism_render import figure_markdown, render_mechanism_markdown

_FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "mechanism" / "figures"
_SVG = {"svg": "http://www.w3.org/2000/svg"}


def test_text_width_cjk_ascii():
    assert ASCII_PX == 8
    assert SPACE_PX == 4
    assert text_width("A") == ASCII_PX
    assert text_width(" ") == SPACE_PX
    assert text_width("中") == FONT_PX
    assert text_width("（") == FONT_PX
    assert text_width("_") == FONT_PX
    assert text_width("Ab") == ASCII_PX * 2
    assert text_width("中A ") == FONT_PX + ASCII_PX + SPACE_PX
    assert text_width("hello_world") == ASCII_PX * 10 + FONT_PX
    assert text_width("（未确认）") == FONT_PX * 5


def test_wrap_keeps_ascii_words_and_ellipsis():
    max_w = 80
    assert wrap("abc def", max_w) == ["abc def"]
    assert wrap("abc defghijk", max_w) == ["abc", "defghijk"]
    assert wrap("hello_world", max_w) == ["hello_wor", "ld"]
    assert wrap("aaaaaaaaaa bbbbbbbbbb cccccccccc", max_w) == ["aaaaaaaaaa", "bbbbbbbb…"]
    assert wrap("A" * 21, max_w) == ["A" * 10, "A" * 8 + "…"]
    assert wrap("中文英文", FONT_PX * 2) == ["中文", "英文"]
    assert wrap("中文英文啊", FONT_PX * 2) == ["中文", "英…"]


def test_unconfirmed_suffix_in_lines():
    step = _step("s", 1, title="决定层数", status="unconfirmed")
    layout = layout_figure([_path("hnswlib", [step])], ["hnswlib"])
    assert layout.rows[0].cells[0] is not None
    assert "".join(layout.rows[0].cells[0].lines) == "决定层数（未确认）"
    confirmed = layout_figure(
        [_path("hnswlib", [_step("s", 1, title="决定层数")])],
        ["hnswlib"],
    )
    assert confirmed.rows[0].cells[0] is not None
    assert "（未确认）" not in "".join(confirmed.rows[0].cells[0].lines)


def test_layout_two_repos_rows_aligned():
    long_title = "查询时先从入口层向下逐层寻找近邻点"
    left = _path(
        "hnswlib",
        [
            _step("L1", 1, title=long_title),
            _step("L2", 2, title="写入上层"),
            _step("L3", 3, title="返回近邻"),
        ],
    )
    right = _path(
        "annoy",
        [_step("R1", 1, title="进入搜索"), _step("R3", 3, title="返回近邻")],
    )
    alignment = PhaseAlignment(
        phase="query",
        step_pairs=[("L1", "R1"), ("L2", None), ("L3", "R3")],
    )
    layout = layout_figure([left, right], ["hnswlib", "annoy"], alignment=alignment, number=1)
    assert layout.figure_id == "fig-4-1"
    assert layout.number == "图 4-1"
    assert layout.caption == "hnswlib 与 annoy：查询流程"
    assert layout.columns == ["hnswlib", "annoy"]
    assert len(layout.rows) == 3
    assert layout.width == PAD * 2 + GUTTER + 2 * (COL_W + LOOP_LANE) + COL_GAP

    first = layout.rows[0]
    assert first.y == PAD + HEADER_H
    assert first.cells[0] is not None and first.cells[1] is not None
    assert len(first.cells[0].lines) == 2
    assert len(first.cells[1].lines) == 1
    assert first.cells[0].y == first.cells[1].y == first.y
    assert first.cells[0].h == first.cells[1].h == first.h
    assert first.h == 2 * LINE_H + 2 * BOX_PAD_Y
    assert first.cells[0].x == PAD + GUTTER
    assert first.cells[1].x == PAD + GUTTER + COL_W + LOOP_LANE + COL_GAP
    assert first.cells[0].w == first.cells[1].w == COL_W

    missing = layout.rows[1]
    assert missing.cells[0] is not None and missing.cells[1] is None
    assert missing.diff is True
    assert missing.cells[0].y == missing.y
    assert missing.h == LINE_H + 2 * BOX_PAD_Y

    right_edge = next(edge for edge in layout.edges if edge.source == "R1" and edge.target == "R3")
    assert right_edge.kind == "next"
    source = first.cells[1]
    target = layout.rows[2].cells[1]
    assert target is not None
    center = source.x + source.w // 2
    assert right_edge.d == f"M {center},{source.y + source.h} V {target.y}"
    assert target.y > missing.y + missing.h


def test_layout_single_repo_uses_single_width():
    layout = layout_figure(
        [_path("hnswlib", [_step("a", 1), _step("b", 2)], phase="build")],
        ["hnswlib"],
        number=2,
    )
    assert layout.width == PAD * 2 + GUTTER + COL_W_SINGLE + LOOP_LANE
    assert layout.number == "图 4-2"
    assert layout.caption == "hnswlib：建索引流程"
    assert len(layout.rows) == 2
    for row in layout.rows:
        assert row.cells[0] is not None
        assert row.cells[0].w == COL_W_SINGLE
        assert row.diff is False
    assert content_max_width(COL_W_SINGLE) == COL_W_SINGLE - 24 - 24
    first = layout.rows[0].cells[0]
    second = layout.rows[1].cells[0]
    assert first is not None and second is not None
    assert second.y == first.y + first.h + ROW_GAP
    assert layout.height == second.y + second.h + PAD + 28


def test_layout_truncates_at_max_rows():
    total = MAX_ROWS + 2
    steps = [_step(f"s{i}", i, title=f"步骤{i}") for i in range(1, total + 1)]
    layout = layout_figure([_path("hnswlib", steps)], ["hnswlib"])
    assert len(layout.rows) == MAX_ROWS
    assert layout.rows[-2].cells[0] is not None
    assert layout.rows[-2].cells[0].step_id == f"s{MAX_ROWS - 1}"
    last = layout.rows[-1].cells[0]
    assert last is not None
    hidden = total - (MAX_ROWS - 1)
    assert last.lines == [f"…其余{hidden}步见下方步骤表"]
    assert last.status == "template"
    assert layout.rows[-1].diff is False
    assert all(cell.step_id != f"s{total}" for row in layout.rows for cell in row.cells if cell)


def test_diff_rules():
    left = _path(
        "left",
        [
            _step("a", 1, status="confirmed", language="cpp"),
            _step("b", 2, status="confirmed", language="cpp"),
            _step("c", 3, status="confirmed", language="python"),
            _step("d", 4, status="confirmed", language="cpp"),
            _step("e", 5, status="confirmed", language="cpp"),
        ],
        phase="build",
    )
    right = _path(
        "right",
        [
            _step("A", 1, status="confirmed", language="cpp"),
            _step("B", 2, status="unconfirmed", language="cpp"),
            _step("C", 3, status="confirmed", language="cpp"),
            _step("E", 5, status="confirmed", language="cpp"),
        ],
        phase="build",
    )
    alignment = PhaseAlignment(
        phase="build",
        step_pairs=[("a", "A"), ("b", "B"), ("c", "C"), ("d", None), ("e", "E")],
    )
    layout = layout_figure([left, right], ["left", "right"], alignment=alignment)
    assert [row.diff for row in layout.rows] == [False, True, True, True, False]
    assert layout.desc == (
        "左栏 left 共 5 步：1 决定层数；2 决定层数；3 决定层数；4 决定层数；5 决定层数。"
        "右栏 right 共 4 步：1 决定层数；2 决定层数（未确认）；3 决定层数；4 决定层数。"
        "第 2 行两者不同：确认程度不同。"
        "第 3 行两者不同：实现语言不同。"
        "第 4 行两者不同：right 无对应步骤。"
    )


def test_loop_edge_on_right_lane():
    path = _path(
        "hnswlib",
        [_step("s1", 1), _step("s2", 2)],
        edges=[
            MechanismEdge(source="s1", target="s2", kind="call"),
            MechanismEdge(source="s2", target="s1", kind="loop"),
        ],
    )
    layout = layout_figure([path], ["hnswlib"])
    loops = [edge for edge in layout.edges if edge.kind == "loop"]
    assert len(loops) == 1
    assert loops[0].label == "循环"
    assert loops[0].source == "s2" and loops[0].target == "s1"
    source = layout.rows[1].cells[0]
    assert source is not None
    right = source.x + source.w
    xs = [int(match.group(1)) for match in re.finditer(r"[MH]\s*(-?\d+)", loops[0].d)]
    assert xs
    assert min(xs) >= right
    assert all(edge.kind != "call" for edge in layout.edges)
    assert any(edge.kind == "next" and edge.source == "s1" and edge.target == "s2" for edge in layout.edges)


def test_svg_deterministic():
    layout = build_figures(_named_explainer("hnsw_like"))[0].layout
    assert render_svg(layout) == render_svg(layout)
    assert "\r" not in render_svg(layout)


def test_svg_escapes_text():
    step = _step("s", 1, title="a<b>&\"c'")
    layout = layout_figure([_path("hnswlib", [step])], ["hnswlib"])
    svg = render_svg(layout)
    assert "a&lt;b&gt;&amp;&quot;c&apos;" in svg
    assert "a<b>" not in svg
    assert "<style" not in svg


def test_svg_has_title_desc_role():
    figure = build_figures(_named_explainer("hnsw_like"))[0]
    root = ET.fromstring(figure.svg)
    assert root.attrib["role"] == "img"
    assert root.attrib["aria-labelledby"] == "fig-4-1-title fig-4-1-desc"
    title = root.find("svg:title", _SVG)
    desc = root.find("svg:desc", _SVG)
    assert title is not None and desc is not None
    assert title.attrib["id"] == "fig-4-1-title"
    assert desc.attrib["id"] == "fig-4-1-desc"
    assert title.text == f"{figure.layout.number} {figure.layout.caption}"
    assert desc.text == figure.layout.desc
    assert "Noto Sans SC" in root.attrib["font-family"]


def test_svg_parses():
    for name in ("hnsw_like", "faiss_like", "lgbm_like"):
        svg = build_figures(_named_explainer(name))[0].svg
        root = ET.fromstring(svg)
        assert root.tag == "{http://www.w3.org/2000/svg}svg"
        assert "<style" not in svg


@pytest.mark.parametrize("name", ["hnsw_like", "faiss_like", "lgbm_like"])
def test_svg_snapshot(name: str):
    figure = build_figures(_named_explainer(name))[0]
    path = _FIXTURES / f"{name}.svg"
    if os.environ.get("MO_UPDATE_FIGURE_SNAPSHOTS") == "1":
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(figure.svg.encode("utf-8"))
    assert path.read_bytes().replace(b"\r\n", b"\n").decode("utf-8") == figure.svg


def test_build_figures_numbers_phases_in_order():
    build = _path("faiss", [_step("b", 1, title="训练中心", phase="build")], phase="build")
    query = _path("faiss", [_step("q", 1, title="查找近邻", phase="query")], phase="query")
    explainer = MechanismExplainer(
        repos=[_repo("faiss", [build, query])],
        alignments=[
            PhaseAlignment(phase="build", step_pairs=[("b", None)]),
            PhaseAlignment(phase="query", step_pairs=[("q", None)]),
        ],
    )
    figures = build_figures(explainer)
    assert [item.phase for item in figures] == ["build", "query"]
    assert [item.layout.number for item in figures] == ["图 4-1", "图 4-2"]
    assert figures[0].svg == render_svg(figures[0].layout)
    assert figures[1].layout.figure_id == "fig-4-2"


def test_export_embeds_data_uri_and_caption():
    explainer = _hnsw_like()
    figure = build_figures(explainer)[0]
    text = render_mechanism_markdown(explainer, safe=lambda value: value)
    assert text is not None
    alt = f"{figure.layout.number} {figure.layout.caption}"
    assert f"![{alt}](data:image/svg+xml;base64," in text
    encoded = text.split("data:image/svg+xml;base64,", 1)[1].split(")", 1)[0]
    assert "\n" not in encoded
    assert base64.b64decode(encoded).decode("utf-8") == figure.svg
    note = (
        f"*{figure.layout.number}　{figure.layout.caption}。"
        "实线框为已确认步骤，虚线框为未确认，底色行表示两者在这一步不同。*"
    )
    assert note in text
    assert text.index(f"![{alt}]") < text.index(note) < text.index("### hnswlib")


def test_export_no_mermaid_by_default(monkeypatch):
    assert Settings(_env_file=None).mechanism_export_mermaid is False
    monkeypatch.setattr(get_settings(), "mechanism_export_mermaid", False)
    text = render_mechanism_markdown(_hnsw_like(), safe=lambda value: value)
    assert text is not None
    assert "data:image/svg+xml;base64," in text
    assert "```mermaid" not in text
    assert "流程图文本（mermaid）" not in text


def test_export_mermaid_when_flag_on(monkeypatch):
    monkeypatch.setattr(get_settings(), "mechanism_export_mermaid", True)
    explainer = _hnsw_like()
    text = render_mechanism_markdown(explainer, safe=lambda value: value)
    assert text is not None
    caption = text.index("底色行表示两者在这一步不同")
    details = text.index("<details><summary>流程图文本（mermaid）</summary>")
    diagram = text.index("```mermaid")
    repo = text.index("### hnswlib")
    assert caption < details < diagram < repo
    assert "flowchart TD" in text
    assert "</details>" in text


def test_export_oversized_svg_omits_data_uri():
    figure = build_figures(_faiss_like())[0]
    huge = figure.model_copy(update={"svg": "x" * (200 * 1024 + 1)})
    text = figure_markdown(huge)
    assert "data:image" not in text
    assert "图过大，见网页版。" in text
    assert figure.layout.number in text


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
    assert snapshot.mechanism_figures == []
    round_trip = ReportSnapshot.model_validate(snapshot.model_dump(mode="json"))
    assert round_trip.mechanism_figures == []
    assert round_trip.provenance == ReportSnapshotProvenance(
        renderer_name="v3", renderer_version="1", source_fingerprint="sha256:x"
    )


def _named_explainer(name: str) -> MechanismExplainer:
    return {
        "hnsw_like": _hnsw_like,
        "faiss_like": _faiss_like,
        "lgbm_like": _lgbm_like,
    }[name]()


def _hnsw_like() -> MechanismExplainer:
    left = _path(
        "hnswlib",
        [
            _step("h1", 1, title="选择入口层"),
            _step("h2", 2, title="沿图向下走"),
            _step("h3", 3, title="收集近邻"),
        ],
    )
    right = _path(
        "Annoy",
        [
            _step("a1", 1, title="进入随机树"),
            _step("a3", 3, title="返回近邻"),
        ],
    )
    return MechanismExplainer(
        repos=[_repo("hnswlib", [left]), _repo("Annoy", [right])],
        alignments=[
            PhaseAlignment(
                phase="query",
                step_pairs=[("h1", "a1"), ("h2", None), ("h3", "a3")],
            )
        ],
    )


def _faiss_like() -> MechanismExplainer:
    path = _path(
        "faiss",
        [
            _step("f1", 1, title="训练中心", phase="build"),
            _step("f2", 2, title="分配列表", phase="build"),
            _step("f3", 3, title="写入倒排", phase="build"),
        ],
        phase="build",
    )
    return MechanismExplainer(
        repos=[_repo("faiss", [path], kind="swig")],
        alignments=[PhaseAlignment(phase="build", step_pairs=[("f1", None), ("f2", None), ("f3", None)])],
    )


def _lgbm_like() -> MechanismExplainer:
    path = _path(
        "lightgbm",
        [
            _step("g1", 1, title="按特征分桶", phase="train"),
            _step("g2", 2, title="寻找最佳分裂", status="unconfirmed", phase="train"),
            _step("g3", 3, title="生成叶子", phase="train"),
        ],
        phase="train",
        edges=[MechanismEdge(source="g3", target="g1", kind="loop")],
    )
    return MechanismExplainer(
        repos=[_repo("lightgbm", [path])],
        alignments=[
            PhaseAlignment(phase="train", step_pairs=[("g1", None), ("g2", None), ("g3", None)])
        ],
    )


def _repo(name: str, paths: list[MechanismPath], *, kind: str = "pybind11") -> RepoMechanism:
    return RepoMechanism(
        source_uri=f"https://example.com/{name}",
        repo_name=name,
        binding_kind=kind,  # type: ignore[arg-type]
        paths=paths,
    )


def _step(
    step_id: str,
    order: int,
    *,
    title: str = "决定层数",
    status: str = "confirmed",
    language: str = "cpp",
    phase: str = "query",
) -> MechanismStep:
    return MechanismStep(
        step_id=step_id,
        order=order,
        phase=phase,  # type: ignore[arg-type]
        title=title,
        what="这一步完成当前函数的工作。",
        why="因为要先完成这一步",
        locations=[
            CodeLocation(
                path=f"{step_id}.h",
                start_line=order,
                end_line=order,
                language=language,  # type: ignore[arg-type]
            )
        ],
        status=status,  # type: ignore[arg-type]
    )


def _path(
    name: str,
    steps: list[MechanismStep],
    *,
    phase: str = "query",
    edges: list[MechanismEdge] | None = None,
) -> MechanismPath:
    return MechanismPath(
        path_id=phase,
        phase=phase,  # type: ignore[arg-type]
        title=name,
        entry=CodeLocation(path=f"{name}/entry.py", start_line=1, end_line=1, language="python"),
        steps=steps,
        edges=edges or [],
    )


def test_align_keeps_right_column_in_order():
    from mo_api.services.mechanism.align import align_phases

    left = _repo("a", [_path("a", [_step(f"a{i}", i) for i in range(1, 5)])])
    right = _repo("b", [_path("b", [_step(f"b{i}", i) for i in range(1, 7)])])
    pairs = align_phases([left, right])[0].step_pairs
    right_ids = [r for _, r in pairs if r]
    assert right_ids == [f"b{i}" for i in range(1, 7)]
    left_ids = [lft for lft, _ in pairs if lft]
    assert left_ids == [f"a{i}" for i in range(1, 5)]

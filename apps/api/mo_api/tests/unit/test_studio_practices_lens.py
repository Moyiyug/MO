"""Studio 工程实践拆解 kind and lens-specific Studio instructions."""

from mo_api.models.notebook import StudioRequest
from mo_api.services import notebook_studio as ns
from mo_api.services.notebook_lens import render_lens_instruction
from mo_api.models.learning_preferences import LensSnapshot

BASE = ("study_guide", "principles", "call_paths", "glossary", "faq", "quiz")


def test_practices_is_a_studio_kind():
    assert StudioRequest(kind="practices").kind == "practices"
    assert ns.KINDS["practices"]["label"] == "工程实践拆解"
    for lens in ("engineering", "balanced", "implementation"):
        assert ns._STUDIO_LENS_TAIL["practices"][lens]


def test_neutral_priority_ignores_practices_so_the_shared_prefix_is_unchanged():
    sections = sorted({s for k in BASE for s in ns.KINDS[k]["priority"]})
    expected = {s: sum(ns.KINDS[k]["priority"].get(s, 3) for k in BASE) / len(BASE) for s in sections}
    assert ns._NEUTRAL_PRIORITY == expected


def test_engineering_instructions_drop_function_and_line_requirements():
    for kind in ("study_guide", "principles", "practices"):
        eng = ns.kind_instruction(kind, "engineering")
        impl = ns.kind_instruction(kind, "implementation")
        assert eng != impl
        assert "行号" not in eng.replace("不写函数名、方法名或行号", "").replace("不写函数名或行号", "")
        assert "行号" in impl
    # kinds without a lens variant keep one instruction
    assert ns.kind_instruction("faq", "engineering") == ns.kind_instruction("faq", "implementation")


def test_practices_structure():
    text = ns.kind_instruction("practices", "balanced")
    for head in ("## 这个仓库在解决什么工程问题", "个值得学的工程实践", "## 如果你要在自己项目里用", "## 和同类做法的比较",
                 "**问题**", "**做法**", "**为什么有效**", "**什么时候不适用**", "**去哪看**", "依据："):
        assert head in text


def test_system_prompt_no_longer_forces_function_names():
    assert "函数/类名（用反引号）和行号范围" not in ns._SYSTEM
    assert "关注视角" in ns._SYSTEM


def test_engineering_lens_tail_limits_identifiers():
    eng = render_lens_instruction(LensSnapshot(lens="engineering"))
    assert "函数名" in eng
    assert "函数名" not in render_lens_instruction(LensSnapshot(lens="balanced")).split("本轮明确")[0]


def test_section_citation_check():
    md = (
        "## 这个仓库在解决什么工程问题\n它做近邻搜索。\n依据：[S1.1]\n\n"
        "## 5 个值得学的工程实践\n概览。\n\n### 实践 1：分层\n- **问题**：慢\n依据：[S1.2]\n\n"
        "### 实践 2：复用内存\n- **问题**：碎片\n\n"
        "## 如果你要在自己项目里用\n- 先做分层。\n依据：[S1.1]\n"
    )
    missing = ns.practices_sections_without_citation(md)
    assert missing == ["实践 2：复用内存"]

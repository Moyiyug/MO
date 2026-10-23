from datetime import datetime, timezone
from types import SimpleNamespace

from mo_api.models.report_v3 import ReportSectionV3, ReportSnapshot, ReportSnapshotProvenance, ReportSnapshotStatus
from mo_api.services import slot_report as sr
from mo_api.services.reader_report_pipeline import splice_untouched_sections


def _snap(parts, head="# T\n\n速读 A"):
    sections = [ReportSectionV3(key=k, title=t, markdown=m, primary_artifact_type="method_assessment")
                for k, t, m in parts]
    md = "\n\n".join([head, *[m for _, _, m in parts]])
    return ReportSnapshot(id="x", task_id="t", version=1, report_template="r", artifact_references=[],
                          sections=sections, markdown=md, status=ReportSnapshotStatus.DRAFT,
                          provenance=ReportSnapshotProvenance(renderer_name="r", renderer_version="1",
                                                              source_fingerprint="f"),
                          created_at=datetime.now(timezone.utc))


def test_only_target_section_changes():
    base = _snap([("conclusion", "旧结论", "## 1. 旧结论\n\nA"), ("method_comparison", "旧对比", "## 2. 旧对比\n\nB")])
    new = _snap([("conclusion", "新结论", "## 1. 新结论\n\nA2"), ("method_comparison", "新对比", "## 2. 新对比\n\nB2")],
                head="# T2\n\n速读 B")
    out = splice_untouched_sections(new, base, "method_comparison")
    assert out.sections[0] == base.sections[0]
    assert out.sections[1] == new.sections[1]
    assert out.markdown == "# T\n\n速读 A\n\n## 1. 旧结论\n\nA\n\n## 2. 新对比\n\nB2"


def test_visibility_change_keeps_full_regeneration():
    base = _snap([("conclusion", "c", "## 1. c\n\nA"), ("method_comparison", "m", "## 2. m\n\nB")])
    new = base.model_copy(update={"sections": [base.sections[0].model_copy(update={"hidden": True}), base.sections[1]]})
    assert splice_untouched_sections(new, base, "method_comparison") is new


def test_conclusion_title_up_to_36_chars_accepted():
    title = "YOLO26 在 COCO 上 40.9–57.5 mAP 的选型边界"
    slot = SimpleNamespace(template="YOLO26 在 COCO 上 mAP 为 40.9–57.5 mAP")
    ch = SimpleNamespace(slots=[slot])
    assert sr.chapter_title(title, ch, set(), None) == title


def test_navigation_line_follows_target_title():
    nav_old = "# T\n\n1. [旧结论](/tasks/t/report/conclusion)\n2. [旧对比](/tasks/t/report/method_comparison)"
    nav_new = "# T\n\n1. [新结论](/tasks/t/report/conclusion)\n2. [新对比](/tasks/t/report/method_comparison)"
    base = _snap([("conclusion", "旧结论", "## 1. 旧结论\n\nA"), ("method_comparison", "旧对比", "## 2. 旧对比\n\nB")], head=nav_old)
    new = _snap([("conclusion", "新结论", "## 1. 新结论\n\nA2"), ("method_comparison", "新对比", "## 2. 新对比\n\nB2")], head=nav_new)
    out = splice_untouched_sections(new, base, "method_comparison")
    assert "[旧结论](/tasks/t/report/conclusion)" in out.markdown
    assert "[新对比](/tasks/t/report/method_comparison)" in out.markdown

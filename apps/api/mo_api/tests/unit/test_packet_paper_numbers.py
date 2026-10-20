"""The method-comparison packet offers the repo's own paper numbers even when the text never names the repo."""

from types import SimpleNamespace as NS

from mo_api.services.reader_report_evidence import SectionEvidencePacketBuilder


def _item(i, text, **kw):
    return NS(id=i, source_type=NS(value="paper"), source_uri="https://arxiv.org/abs/2606.03748", locator=f"p{i}",
              quote_or_summary=text, **kw)


def test_own_paper_and_alias_model_rows_reach_the_table_packet():
    items = {
        "own": _item("own", "YOLO26 在 COCO 上达到 40.9–57.5 mAP", paper_scoped=True,
                     repo_url="https://github.com/ultralytics/ultralytics", paper_role="original", model=None, dataset=None),
        "alias": _item("alias", "YOLOv8x 在 COCO test-dev 上 AP 53.9%", paper_scoped=True, repo_url=None,
                       paper_role="survey", model="YOLOv8x", dataset="COCO"),
        "app": _item("app", "YOLOv8n 0.92 mAP on polyps", paper_scoped=True, repo_url=None,
                     paper_role="application", model="YOLOv8n", dataset="polyps"),
        "other": _item("other", "Faster R-CNN 71.8 mAP", paper_scoped=True, repo_url=None,
                       paper_role="related", model="Faster R-CNN", dataset="VOC"),
    }
    selected: set[str] = set()
    SectionEvidencePacketBuilder._add_numeric_comparison_evidence(
        ["https://github.com/ultralytics/ultralytics"], items, selected)
    assert selected == {"own", "alias"}

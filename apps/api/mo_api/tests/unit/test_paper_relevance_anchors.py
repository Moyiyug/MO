"""Generic code identifiers must not make an unrelated paper look on topic."""

from mo_api.models.paper import PaperCandidate, PaperIds, PaperRecord
from mo_api.services.papers.quality import relevance
from mo_api.services.papers.queries import QueryContext, anchor_terms


def test_step_terms_are_not_anchors():
    ctx = QueryContext(
        repo_url="https://github.com/ultralytics/ultralytics",
        repo_name="ultralytics",
        readme_title="Ultralytics YOLO",
        goal="compare",
        step_terms=["train", "build_dataset", "ClassifyHead"],
        other_repo_name=None,
    )
    anchors = anchor_terms(ctx)
    assert "ultralytics" in anchors
    assert not {"train", "build", "dataset", "classify", "class"} & set(anchors)


def _paper(title: str) -> PaperRecord:
    return PaperRecord(ids=PaperIds(doi="10.1/x"), title=title, abstract="we train a model", year=2010)


def test_non_primary_repo_citation_gets_no_free_relevance():
    unrelated = PaperCandidate(
        record=_paper("Shape-from-shading: a survey"),
        origin="repo_citation",
        origin_detail="docs/datasets/depth.md#L82",
        repo_url="https://github.com/ultralytics/ultralytics",
        protected=False,
    )
    score, _ = relevance(unrelated, ["ultralytics", "yolo"], None, None)
    assert score < 0.35
    own = unrelated.model_copy(update={"protected": True})
    assert relevance(own, ["ultralytics", "yolo"], None, None)[0] == 1.0

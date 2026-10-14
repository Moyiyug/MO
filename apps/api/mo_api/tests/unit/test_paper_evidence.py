"""Evidence rows for verified paper-card fields. No network."""

from __future__ import annotations

from mo_api.models.enums import MaterialType, SourceType
from mo_api.models.paper import CardField, KeyNumber, PaperCard, PaperPick, PaperScoutResult
from mo_api.services.papers.evidence import record_paper_evidence

_QUOTE = "Hierarchical graphs are slow to scan every stored vector."


class _Evidence:
    def __init__(self) -> None:
        self.items = []

    def add(self, item):
        self.items.append(item)
        return item.id


def _card(*, verified_method: bool) -> PaperCard:
    return PaperCard(
        paper_key="arxiv:1603.09320",
        title="HNSW",
        year=2018,
        url="https://arxiv.org/abs/1603.09320",
        fulltext_kind="abstract_only",
        problem=CardField(text="扫描太慢", quote=_QUOTE, section="Abstract", verified=True),
        method=CardField(
            text="分层图",
            quote="We build a navigable small world for nearest neighbor search.",
            section="Method",
            verified=verified_method,
        ),
        key_numbers=[
            KeyNumber(
                metric="recall",
                value="0.95",
                setting="SIFT",
                quote="Recall reaches 0.95 on the SIFT dataset today.",
                verified=True,
            )
        ],
        status="partial",
    )


def test_records_only_verified_fields() -> None:
    service = _Evidence()
    result = PaperScoutResult(
        picks=[
            PaperPick(
                paper_key="arxiv:1603.09320",
                role="original",
                repo_url="https://github.com/nmslib/hnswlib",
                score=0.9,
                reason="原始论文",
                origin="repo_citation",
            )
        ],
        cards=[_card(verified_method=False)],
        status="partial",
    )
    updated = record_paper_evidence(service, "task-1", result)
    locators = [item.locator for item in service.items]
    assert locators == ["card#problem", "card#number-0"]
    assert "card#method" not in locators
    assert all(item.source_type is SourceType.PAPER for item in service.items)
    assert service.items[0].quote_or_summary == f"扫描太慢\n> {_QUOTE}"
    assert updated.evidence_index == {
        "arxiv:1603.09320#card#problem": service.items[0].id,
        "arxiv:1603.09320#card#number-0": service.items[1].id,
    }


def test_locator_and_material_type() -> None:
    service = _Evidence()
    cited = _card(verified_method=True)
    background = cited.model_copy(
        update={"paper_key": "doi:10.1000/background", "url": "https://doi.org/10.1000/background"}
    )
    result = PaperScoutResult(
        picks=[
            PaperPick(
                paper_key=cited.paper_key,
                role="original",
                repo_url="https://github.com/nmslib/hnswlib",
                score=0.9,
                reason="原始论文",
                origin="repo_citation",
            ),
            PaperPick(
                paper_key=background.paper_key,
                role="related",
                repo_url="https://github.com/nmslib/hnswlib",
                score=0.5,
                reason="相关工作",
                origin="keyword_search",
            ),
        ],
        cards=[cited, background],
        status="partial",
    )
    record_paper_evidence(service, "task-1", result)
    by_uri = {}
    for item in service.items:
        by_uri.setdefault(item.source_uri, set()).add(item.material_type)
    assert by_uri["https://arxiv.org/abs/1603.09320"] == {MaterialType.OFFICIAL_REPO_PAPER}
    assert by_uri["https://doi.org/10.1000/background"] == {MaterialType.BACKGROUND_REFERENCE}
    assert {item.locator for item in service.items if item.source_uri.endswith("1603.09320")} == {
        "card#problem",
        "card#method",
        "card#number-0",
    }

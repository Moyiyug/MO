"""Paper quotes attach only to mechanism steps in the same repository."""

from mo_api.models.mechanism import (
    CodeLocation,
    MechanismExplainer,
    MechanismPath,
    MechanismStep,
    RepoMechanism,
)
from mo_api.models.paper import CardField, PaperCard, PaperPick
from mo_api.services.papers.mechanism_links import link_steps
from mo_api.tests.unit.fixtures_mechanism import HNSW_LIKE

REPO = "https://github.com/nmslib/hnswlib"
OTHER = "https://github.com/facebookresearch/faiss"


def test_generic_terms_ignored() -> None:
    step = _step("s", title="init data", symbol="get", params=["value", "set"])
    card = _card("p", "get the data value from init and set the index")
    assert link_steps(_explainer([step]), [_pick("p")], [card]) == []


def test_two_terms_link() -> None:
    step = _step("s", title="graph layer")
    quote = "A graph layer index stores neighbors for this method."
    links = link_steps(_explainer([step]), [_pick("p")], [_card("p", quote)])
    assert len(links) == 1
    assert links[0].step_id == "s"
    assert links[0].quote == quote
    assert set(links[0].matched_terms) == {"graph", "layer"}


def test_long_identifier_single_hit() -> None:
    step = _step("s", title="参数", symbol="efSearch")
    quote = "The construction routine sets efSearch before the walk starts."
    links = link_steps(_explainer([step]), [_pick("p")], [_card("p", quote)])
    assert len(links) == 1
    assert "efSearch" in links[0].matched_terms
    short = _card("p", "The search loop is the only overlap in this sentence.")
    assert link_steps(_explainer([step]), [_pick("p")], [short]) == []


def test_unverified_fields_not_used() -> None:
    step = _step("s", title="graph layer")
    quote = "A graph layer index stores neighbors for this method."
    card = _card("p", quote, verified=False)
    assert link_steps(_explainer([step]), [_pick("p")], [card]) == []


def test_other_repo_not_linked() -> None:
    step = _step("s", title="graph layer")
    quote = "A graph layer index stores neighbors for this method."
    links = link_steps(_explainer([step]), [_pick("p", OTHER)], [_card("p", quote)])
    assert links == []


def test_caps_per_step_and_paper() -> None:
    shared = _step("shared", title="alpha beta gamma", order=1)
    high = _card("high", "alpha beta gamma appear together in this method quote.")
    low = _card("low", "alpha beta appear in this shorter method quote.")
    one_step = link_steps(_explainer([shared]), [_pick("high"), _pick("low")], [high, low])
    assert [item.paper_key for item in one_step] == ["high"]

    steps = [
        _step("s5", title="alpha beta gamma delta epsilon", order=5),
        _step("s1", title="alpha beta gamma delta", order=1),
        _step("s2", title="alpha beta gamma", order=2),
        _step("s3", title="alpha beta", order=3),
        _step("s4", title="alpha beta", order=4),
    ]
    broad = _card("broad", "alpha beta gamma delta epsilon are all named in this method quote.")
    links = link_steps(_explainer(steps), [_pick("broad")], [broad], max_per_paper=3)
    assert [item.step_id for item in links] == ["s1", "s2", "s5"]


def test_no_mechanism_returns_empty() -> None:
    card = _card("p", "A graph layer index stores neighbors for this method.")
    assert link_steps(None, [_pick("p")], [card]) == []
    assert link_steps(MechanismExplainer(repos=[]), [_pick("p")], [card]) == []


def test_hnswlib_fixture_links() -> None:
    header = HNSW_LIKE["hnswlib/hnswalg.h"]
    assert "void searchBaseLayer(" in header
    assert "void addPoint(" in header
    search = _step("search", title="搜索", symbol="searchBaseLayer", order=2)
    add = _step("add", title="插入", symbol="addPoint", order=1)
    quote = (
        "HNSW inserts with addPoint and then scans candidates in searchBaseLayer "
        "before returning neighbors."
    )
    links = link_steps(
        _explainer([search, add], repo=REPO),
        [_pick("hnsw", REPO)],
        [_card("hnsw", quote)],
    )
    assert {item.step_id for item in links} >= {"search", "add"}
    assert all(item.paper_key == "hnsw" for item in links)


def _step(step_id: str, *, title: str, symbol: str | None = None, params: list[str] | None = None, order: int = 1) -> MechanismStep:
    return MechanismStep(
        step_id=step_id,
        order=order,
        phase="query",
        title=title,
        what="完成这一步",
        params=list(params or []),
        locations=[CodeLocation(path="hnswalg.h", start_line=1, end_line=2, symbol=symbol)],
        status="confirmed",
    )


def _explainer(steps: list[MechanismStep], repo: str = REPO) -> MechanismExplainer:
    path = MechanismPath(
        path_id="p",
        phase="query",
        title="查询",
        entry=CodeLocation(path="hnswalg.h", start_line=1, end_line=1),
        steps=steps,
    )
    return MechanismExplainer(repos=[RepoMechanism(source_uri=repo, repo_name="hnswlib", paths=[path])])


def _pick(paper_key: str, repo: str = REPO) -> PaperPick:
    return PaperPick(
        paper_key=paper_key,
        role="original",
        repo_url=repo,
        score=0.8,
        reason="仓库引用了这篇论文",
        origin="repo_citation",
    )


def _card(paper_key: str, quote: str, *, verified: bool = True) -> PaperCard:
    field = CardField(text="方法说明", quote=quote, section="method", verified=verified)
    return PaperCard(
        paper_key=paper_key,
        title="HNSW",
        url="https://arxiv.org/abs/1603.09320",
        fulltext_kind="abstract_only",
        method=field,
        status="extracted",
    )

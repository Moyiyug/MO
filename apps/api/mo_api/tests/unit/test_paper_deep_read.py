import asyncio
from types import SimpleNamespace

from mo_api.adapters.paper_research.base import PaperAnswer, PaperContext
from mo_api.services.papers.deep_read import deep_read_gap, pick_fulltext_papers


def _card(key, url, kind="pdf", title="T"):
    return SimpleNamespace(paper_key=key, url=url, fulltext_kind=kind, title=title)


def _pick(key, role, repo="https://github.com/nmslib/hnswlib"):
    return SimpleNamespace(paper_key=key, role=role, repo_url=repo)


class _Ledger:
    def __init__(self):
        self.items = []

    def list_by_task(self, task_id):
        return list(self.items)

    def add(self, item):
        self.items.append(item)
        return item.id


def test_pick_prefers_fulltext_non_application_papers():
    cards = [_card("a", "https://arxiv.org/abs/1", kind="abstract_only"), _card("b", "https://arxiv.org/abs/2"),
             _card("c", "https://arxiv.org/abs/3"), _card("d", "https://arxiv.org/abs/4")]
    picks = [_pick("a", "original"), _pick("b", "application"), _pick("c", "related"), _pick("d", "original")]
    chosen = pick_fulltext_papers(cards, picks, 2)
    assert [c.paper_key for c, _ in chosen] == ["d", "c"]


def test_deep_read_adds_cited_rows_once():
    card = _card("arxiv:1603.09320", "https://arxiv.org/abs/1603.09320", title="HNSW")
    paper = SimpleNamespace(path="/tmp/x.pdf", source_url=card.url)
    ctx = PaperContext(text="chunk", source_name=card.url, locator="Malkov2016 · 第 6 页", summary="M 取 5–48。",
                       quote="a reasonable range of M is from 5 to 48", chunk_name="Malkov2016 pages 6-6")

    class _Adapter:
        async def query_papers(self, paths, question, *, task_id, papers=None):
            assert "M 的取值" in question and paths == ["/tmp/x.pdf"]
            return PaperAnswer(answer="M 合理范围 5–48（Malkov2016 第6页）", contexts=[ctx, ctx])

    async def _mat(urls, cache_dir):
        return [paper], []

    ledger = _Ledger()
    settings = SimpleNamespace(paper_index_dir="/tmp", paperqa_gap_top_n=2)
    run = lambda: asyncio.run(deep_read_gap(task_id="t", gap_query="M 的取值怎么选", cards=[card],
                                            picks=[_pick(card.paper_key, "original")], evidence_service=ledger,
                                            settings=settings, adapter=_Adapter(), materialize=_mat))
    out = run()
    assert out.status == "ok" and len(out.evidence_ids) == 1
    row = ledger.items[0]
    assert row.paper_role == "original" and row.repo_url and row.quote_or_summary.endswith("from 5 to 48")
    assert run().evidence_ids == []  # second round: already in the ledger


def test_deep_read_skips_without_gap_question_or_fulltext():
    settings = SimpleNamespace(paper_index_dir="/tmp", paperqa_gap_top_n=2)
    assert asyncio.run(deep_read_gap(task_id="t", gap_query=" ", cards=[], picks=[], evidence_service=_Ledger(),
                                     settings=settings)).status == "skipped"
    card = _card("k", "https://doi.org/x", kind="abstract_only")
    out = asyncio.run(deep_read_gap(task_id="t", gap_query="q", cards=[card], picks=[_pick("k", "original")],
                                    evidence_service=_Ledger(), settings=settings))
    assert out.status == "skipped" and "全文" in out.reason


def test_arxiv_abstract_only_card_is_readable_and_role_filter_applies():
    from types import SimpleNamespace as NS
    from mo_api.services.papers.deep_read import pick_fulltext_papers

    cards = [
        NS(paper_key="arxiv:2606.03748", url="https://arxiv.org/abs/2606.03748", fulltext_kind="abstract_only", title="YOLO26"),
        NS(paper_key="doi:10.1/x", url="https://doi.org/10.1/x", fulltext_kind="abstract_only", title="app"),
        NS(paper_key="arxiv:2304.00501", url="https://arxiv.org/abs/2304.00501", fulltext_kind="pdf", title="survey"),
    ]
    picks = [NS(paper_key="arxiv:2606.03748", role="original"), NS(paper_key="doi:10.1/x", role="survey"),
             NS(paper_key="arxiv:2304.00501", role="survey")]
    got = pick_fulltext_papers(cards, picks, 3)
    assert [c.title for c, _ in got] == ["YOLO26", "survey"]
    assert [c.title for c, _ in pick_fulltext_papers(cards, picks, 3, ("original",))] == ["YOLO26"]


def test_task_papers_are_read_first_and_inherit_the_scout_original_role():
    title = "Efficient and robust approximate nearest neighbor search using HNSW graphs"
    scout_original = _card("doi:10.1109/tpami.2018.2889473", "https://doi.org/10.1109/tpami.2018.2889473",
                           kind="abstract_only", title=title)
    rag = _card("arxiv:2402.19473", "https://arxiv.org/abs/2402.19473", title="RAG survey")
    picks = [_pick(scout_original.paper_key, "original"), _pick(rag.paper_key, "survey", repo=None)]
    user = "https://arxiv.org/abs/1603.09320"
    mats = {user: SimpleNamespace(path="/tmp/h.pdf", source_url=user, title=title, citation="Malkov2016"),
            rag.url: SimpleNamespace(path="/tmp/r.pdf", source_url=rag.url, title="RAG survey", citation="X")}
    asked = []

    async def _mat(urls, cache_dir):
        asked.append(list(urls))
        return [mats[u] for u in urls], []

    ctx = PaperContext(text="c", source_name=user, locator="Malkov2016 · 第 8 页", summary="M 取 6–48。",
                       quote="Typical close to optimal M are between 6 and 48", chunk_name="Malkov2016 pages 8-8")

    class _Adapter:
        async def query_papers(self, paths, question, *, task_id, papers=None):
            assert paths[0] == "/tmp/h.pdf"
            return PaperAnswer(answer="M 6–48", contexts=[ctx])

    ledger = _Ledger()
    out = asyncio.run(deep_read_gap(task_id="t", gap_query="M 怎么选", cards=[scout_original, rag], picks=picks,
                                    evidence_service=ledger, settings=SimpleNamespace(paper_index_dir="/tmp", paperqa_gap_top_n=2),
                                    adapter=_Adapter(), materialize=_mat, task_paper_urls=(user,)))
    assert out.papers[0] == user and asked[0] == [user]
    row = ledger.items[0]
    assert row.source_uri == user and row.paper_role == "original" and row.paper_title == title


def test_pick_accepts_extra_roles_like_application():
    # the task-paper title lookup passes roles + ("application",); index into the passed roles
    cards = [_card("a", "https://arxiv.org/abs/1"), _card("o", "https://arxiv.org/abs/2")]
    picks = [_pick("a", "application"), _pick("o", "original")]
    got = pick_fulltext_papers(cards, picks, 5, ("original", "survey", "benchmark", "related", "application"))
    assert [c.paper_key for c, _p in got] == ["o", "a"]

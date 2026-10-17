import asyncio

from mo_api.adapters.paper_sources.base import SourceBudgetExceeded
from mo_api.models.paper import PaperIds, PaperRecord
from mo_api.services.papers import fulltext


class _Cache:
    def get_record(self, key):
        return None

    def upsert_record(self, *a, **k):
        raise AssertionError("abstract fallback must not be cached as fulltext")


class _Settings:
    paper_scout_fulltext_chars = 5000


def test_request_budget_exhaustion_falls_back_to_abstract(monkeypatch):
    async def boom(*a, **k):
        raise SourceBudgetExceeded("spent")

    monkeypatch.setattr(fulltext, "_download_text", boom)
    record = PaperRecord(ids=PaperIds(arxiv_id="1603.09320"), title="t", abstract="An abstract sentence here.", year=2020)
    text = asyncio.run(fulltext.load_paper_text(object(), _Cache(), record, _Settings()))
    assert text.kind == "abstract_only"

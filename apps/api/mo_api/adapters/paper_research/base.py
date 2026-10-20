"""PaperResearch 适配器抽象（MO_Backend §7.3 / §7.4）。"""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Literal

from pydantic import BaseModel, Field, model_validator


class PaperContext(BaseModel):
    """paper-qa 单条检索上下文。"""

    text: str
    source_name: str
    locator: str | None = None
    summary: str = ""
    quote: str = ""
    pages: str | None = None
    section: str | None = None
    score: int = 0
    docname: str = ""
    chunk_name: str = ""
    # model/dataset/metric/value/setting when the quote reports a checked number
    measurement: dict[str, str] | None = None
    # summary clauses whose numbers come from different source lines/sentences (table misparse)
    mixed_row_claims: list[str] = Field(default_factory=list)


class PaperAnswer(BaseModel):
    answer: str = ""
    contexts: list[PaperContext] = Field(default_factory=list)
    cannot_answer: bool = False
    # Numbers in the answer that none of the retrieved chunks contain.
    unsupported_numbers: list[str] = Field(default_factory=list)


class WebSource(BaseModel):
    url: str
    summary: str = ""


class WebResearchResult(BaseModel):
    report: str = ""
    sources: list[WebSource] = Field(default_factory=list)
    fetched_pages: int | None = None
    status: Literal["complete", "partial", "failed"] = "complete"
    diagnostic_codes: list[str] = Field(default_factory=list)
    diagnostics: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def empty_sources_are_not_complete(self) -> "WebResearchResult":
        # Callers may omit status. An empty source list is a gap, not success.
        if not self.sources and self.status != "failed":
            self.status = "failed"
        return self

    @property
    def citable_page_count(self) -> int:
        if self.fetched_pages is not None:
            return self.fetched_pages
        return len(self.sources)


class PaperResearchError(Exception):
    """论文调研失败（脱敏消息）。"""


class PaperResearchAdapter(ABC):
    @abstractmethod
    async def query_papers(
        self,
        doc_paths: list[str],
        question: str,
        *,
        task_id: str,
    ) -> PaperAnswer:
        """对给定文档路径执行 paper-qa 查询。"""


class WebResearchAdapter(ABC):
    @abstractmethod
    async def research(
        self,
        query: str,
        *,
        report_type: str = "research_report",
    ) -> WebResearchResult:
        """联网背景调研（受 allow_web_search 门控）。"""

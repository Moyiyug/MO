"""Paper scout models (P5). Pure data; no network imports."""

from __future__ import annotations

import re
from typing import Any, Literal

from pydantic import BaseModel, Field, model_validator

SCHEMA_VERSION = "paper-scout-v1"
CARD_VERSION = "paper-card-v2"  # v2: P1-4 semantic support check

NO_GOOD_PAPERS = "没有找到足够相关的论文"

PaperRole = Literal["original", "survey", "benchmark", "application", "related"]
SeedOrigin = Literal["repo_citation", "citation_graph", "keyword_search", "user_paper"]
SourceName = Literal["arxiv", "openalex", "semantic_scholar", "crossref"]
FulltextKind = Literal["arxiv_html", "pdf", "abstract_only"]
CardStatus = Literal["extracted", "partial", "template"]
VenueType = Literal["conference", "journal", "preprint", "other", "unknown"]
SourceStatus = Literal["ok", "unavailable", "rate_limited", "skipped"]
ScoutStatus = Literal["ok", "partial", "skipped", "failed"]

_ARXIV_VER = re.compile(r"v\d+$")
_ARXIV_NEW = re.compile(r"\d{4}\.\d{4,5}")
_ARXIV_OLD = re.compile(r"[a-zA-Z][a-zA-Z.\-]*/\d{7}")
_TITLE_PUNCT = re.compile(r"[^\w\s]", re.UNICODE)
_TITLE_SPACE = re.compile(r"\s+")


def normalize_arxiv_id(raw: str | None) -> str | None:
    """'arXiv:1603.09320v4' / 'https://arxiv.org/abs/1603.09320v2' -> '1603.09320'.

    Unrecognized text returns None. Old ids such as 'cs/0112017' are kept.
    """
    if raw is None:
        return None
    text = raw.strip()
    if not text:
        return None
    lowered = text.lower()
    if "arxiv.org/" in lowered:
        path = text.split("arxiv.org/", 1)[1]
        path = path.split("?", 1)[0].split("#", 1)[0].strip("/")
        for prefix in ("abs/", "pdf/", "html/", "ps/", "e-print/", "format/"):
            if path.lower().startswith(prefix):
                path = path[len(prefix):]
                break
        text = path
    if text.lower().startswith("arxiv:"):
        text = text.split(":", 1)[1].strip()
    if text.lower().endswith(".pdf"):
        text = text[:-4]
    text = text.strip().strip("/")
    text = _ARXIV_VER.sub("", text)
    new = _ARXIV_NEW.fullmatch(text)
    if new:
        return new.group(0)
    old = _ARXIV_OLD.fullmatch(text)
    if old:
        return old.group(0)
    return None


def normalize_doi(raw: str | None) -> str | None:
    """Drop doi.org / 'doi:' prefixes, lowercase, strip trailing punctuation.

    Values that do not start with '10.' return None.
    """
    if raw is None:
        return None
    text = raw.strip()
    if not text:
        return None
    lowered = text.lower()
    for prefix in (
        "https://doi.org/",
        "http://doi.org/",
        "https://dx.doi.org/",
        "http://dx.doi.org/",
        "doi:",
    ):
        if lowered.startswith(prefix):
            text = text[len(prefix):].strip()
            lowered = text.lower()
            break
    text = text.rstrip(".,;)]").lower()
    if not text.startswith("10."):
        return None
    return text


def normalize_title(title: str) -> str:
    """Lowercase, drop punctuation, and collapse whitespace for dedupe."""
    text = title.casefold()
    text = _TITLE_PUNCT.sub(" ", text).replace("_", " ")
    return _TITLE_SPACE.sub(" ", text).strip()


def paper_url(ids: PaperIds) -> str:
    """Reader-facing link: arXiv abs, else DOI, else the OpenAlex work page."""
    if ids.arxiv_id:
        return f"https://arxiv.org/abs/{ids.arxiv_id}"
    if ids.doi:
        return f"https://doi.org/{ids.doi}"
    if ids.openalex_id:
        return f"https://openalex.org/{ids.openalex_id}"
    return f"https://www.semanticscholar.org/paper/{ids.s2_id}"


class PaperIds(BaseModel):
    arxiv_id: str | None = None
    doi: str | None = None
    openalex_id: str | None = None
    s2_id: str | None = None

    @model_validator(mode="after")
    def _normalize_and_require_one(self) -> PaperIds:
        self.arxiv_id = normalize_arxiv_id(self.arxiv_id)
        self.doi = normalize_doi(self.doi)
        openalex = (self.openalex_id or "").strip()
        if "openalex.org/" in openalex.lower():
            openalex = openalex.split("openalex.org/", 1)[1].strip("/")
        self.openalex_id = openalex or None
        s2 = (self.s2_id or "").strip()
        self.s2_id = s2 or None
        if not any((self.arxiv_id, self.doi, self.openalex_id, self.s2_id)):
            raise ValueError("paper ids require at least one identifier")
        return self

    @property
    def key(self) -> str:
        if self.arxiv_id:
            return f"arxiv:{self.arxiv_id}"
        if self.doi:
            return f"doi:{self.doi}"
        if self.openalex_id:
            return f"openalex:{self.openalex_id}"
        return f"s2:{self.s2_id}"


class PaperRecord(BaseModel):
    ids: PaperIds
    title: str
    abstract: str = ""
    authors: list[str] = Field(default_factory=list, max_length=20)
    year: int | None = None
    venue: str | None = None
    venue_type: VenueType = "unknown"
    cited_by_count: int | None = None
    influential_citations: int | None = None
    is_retracted: bool = False
    is_oa: bool = False
    oa_url: str | None = None
    pdf_url: str | None = None
    concepts: list[str] = Field(default_factory=list, max_length=12)
    publication_types: list[str] = Field(default_factory=list)
    sources: list[SourceName] = Field(default_factory=list)


class PaperCandidate(BaseModel):
    record: PaperRecord
    origin: SeedOrigin
    origin_detail: str
    repo_url: str
    protected: bool = False
    signals: dict[str, float] = Field(default_factory=dict)
    score: float = 0.0
    rejected: str | None = None


class PaperPick(BaseModel):
    paper_key: str
    role: PaperRole
    repo_url: str
    score: float
    reason: str = Field(max_length=200)
    origin: SeedOrigin
    signals: dict[str, Any] = Field(default_factory=dict)


class CardField(BaseModel):
    text: str = Field(max_length=400)
    quote: str = Field(max_length=300)
    section: str = Field(max_length=40)
    verified: bool = False
    support: str = ""  # P1-4 semantic check: "", supported, partial, unsupported, contradicted


class KeyNumber(BaseModel):
    metric: str = Field(max_length=60)
    value: str = Field(max_length=40)
    setting: str = Field(max_length=160)
    quote: str = Field(max_length=300)
    verified: bool = False
    model: str = Field(default="", max_length=80)  # evaluated model / variant, e.g. YOLOv5x
    dataset: str = Field(default="", max_length=80)  # empty when the paper does not name one


class PaperCard(BaseModel):
    paper_key: str
    card_version: str = CARD_VERSION
    title: str
    year: int | None = None
    venue: str | None = None
    url: str
    fulltext_kind: FulltextKind
    problem: CardField | None = None
    method: CardField | None = None
    rationale: CardField | None = None
    setup: CardField | None = None
    key_numbers: list[KeyNumber] = Field(default_factory=list, max_length=5)
    limitations: CardField | None = None
    status: CardStatus
    cost_tokens: int = 0
    paper_type: str = ""  # model's reading of the paper type; the program's role stays authoritative
    evaluated_model: str = ""
    dataset: str = ""
    claims: list[CardField] = Field(default_factory=list, max_length=4)


class StepPaperLink(BaseModel):
    repo_url: str
    step_id: str
    paper_key: str
    matched_terms: list[str] = Field(default_factory=list)
    quote: str = Field(max_length=300)


class PaperScoutResult(BaseModel):
    schema_version: str = SCHEMA_VERSION
    picks: list[PaperPick] = Field(default_factory=list)
    cards: list[PaperCard] = Field(default_factory=list)
    step_links: list[StepPaperLink] = Field(default_factory=list)
    rejected_preview: list[dict[str, Any]] = Field(default_factory=list, max_length=10)
    source_status: dict[str, SourceStatus] = Field(default_factory=dict)
    status: ScoutStatus
    skip_reason: str | None = None
    calls_used: int = 0
    evidence_index: dict[str, str] = Field(default_factory=dict)

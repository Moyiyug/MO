"""Read cited metrics from an attached notebook's full-text papers."""

import asyncio
import re

from sqlmodel import Session

from ..models.paper import normalize_arxiv_id, normalize_doi
from ..services.notebook_ask_papers import ask_papers
from ..services.notebook_service import CHUNK_EVIDENCE_PREFIX, NotebookService
from ..storage.db import get_engine
from .compare import numbers_from_text

_REF = re.compile(r"S[1-9]\d*\.[1-9]\d*")


class _NotebookReader:
    """Release the database connection between PaperQA's asynchronous calls."""

    def __init__(self, paper_ref: str | None):
        self.reference = (paper_ref or "").strip().casefold()
        doi = normalize_doi(self.reference)
        arxiv = normalize_arxiv_id(self.reference)
        self.key = f"doi:{doi}" if doi else (f"arxiv:{arxiv}" if arxiv else self.reference)

    def _matches(self, source):
        if not self.reference:
            return True
        key = str((source.meta or {}).get("paper_key") or "").casefold()
        return key == self.key or self.reference in ((source.url or "").casefold(), source.title.casefold())

    def _read(self, method, notebook_id, *args, **kwargs):
        with Session(get_engine()) as session:
            return getattr(NotebookService(session), method)(notebook_id, *args, **kwargs)

    def _source_rows(self, notebook_id):
        return [row for row in self._read("_source_rows", notebook_id) if self._matches(row)]

    def enabled_chunks(self, notebook_id):
        return [(chunk, source) for chunk, source in self._read("enabled_chunks", notebook_id) if self._matches(source)]

    def search(self, notebook_id, question, **kwargs):
        return self._read("search", notebook_id, question, **kwargs)


async def paper_claims(run, hint: str) -> tuple[list[dict], str | None]:
    notebook_id = run.notebook_id
    if not notebook_id:
        return [], "NOTEBOOK_REQUIRED：请先关联包含论文全文的笔记本"
    reader = _NotebookReader(getattr(run, "paper_ref", None))
    try:
        result = await asyncio.wait_for(
            ask_papers(reader, notebook_id, f"Find the exact reported metrics and their source passages: {hint}"), 90
        )
        if result["status"] != "ok":
            reason = result.get("reason", "").split(":", 1)[0]
            code = reason if reason in {"NO_FULLTEXT_PAPERS", "NO_PASSAGES", "TIMEOUT", "PAPERQA_ERROR", "CANNOT_ANSWER"} else "CANNOT_ANSWER"
            return [], f"{code}：未找到可核查的论文指标"
        cited_ids = set(result.get("evidence_ids", ()))
        chunks = {f"S{source.ordinal}.{chunk.chunk_index + 1}": (chunk, source)
                  for chunk, source in reader.enabled_chunks(notebook_id)
                  if source.kind == "paper" and not (source.meta or {}).get("abstract_only")}
        claims = []
        seen = set()
        for item in result.get("results", ()):
            ref = item.get("ref", "")
            pair = chunks.get(ref) if _REF.fullmatch(ref) else None
            if pair is None:
                continue
            chunk, source = pair
            evidence_id = CHUNK_EVIDENCE_PREFIX + chunk.id
            quote_parts = (item.get("quote") or "").split()
            if evidence_id not in cited_ids or not quote_parts:
                continue
            quote = re.search(r"\s+".join(map(re.escape, quote_parts)), chunk.text)
            if quote is None:
                continue
            location = {key: value for key, value in (chunk.meta or {}).items() if key in {"page", "heading", "section"}}
            for claim in numbers_from_text(quote.group(), f"Notebook:[{ref}]", hint):
                key = (ref, claim["metric"], claim["value"], claim.get("setting"))
                if key not in seen:
                    seen.add(key)
                    claims.append({**claim, "ref": ref, "evidence_id": evidence_id,
                                   "source_title": source.title, "location": location})
        return (claims, None) if claims else ([], "NO_CITED_METRICS：论文引文没有可核查的数值")
    except TimeoutError:
        return [], "TIMEOUT：论文指标读取超时"
    except Exception:
        return [], "PAPERQA_UNAVAILABLE：无法读取笔记本论文"

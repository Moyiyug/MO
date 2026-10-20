"""Per-concept mastery for a notebook (flashcards today; quiz and guided learning reuse it).

One row per (notebook, normalized concept). Every signal increments ``attempts`` and the
matching counter and moves ``last_seen``; ``status`` is the latest judgement.
"""

from __future__ import annotations

import re
import unicodedata
import uuid
from datetime import datetime, timezone

from sqlmodel import Session, select

from ..models.notebook import ConceptMastery
from ..storage.agent_tables import NotebookConceptMasteryTable
from .notebook_service import NotebookService

_SEPARATORS = re.compile(r"\s*[/／、,，;；|]\s*")
_CALL_PARENS = re.compile(r"\(\s*\)")


def concept_key(term: str) -> str:
    """Normalize a term so `addPoint()`, ``addPoint`` and ' AddPoint ' are one concept.

    Mirror of ``conceptKey`` in apps/web/src/features/notebook/glossary.ts; keep them in sync.
    """
    text = unicodedata.normalize("NFKC", term).replace("`", "")
    text = _CALL_PARENS.sub("", text)
    text = _SEPARATORS.sub(" / ", text)
    text = re.sub(r"\s+", " ", text).strip().strip("。.：:").strip().lower()
    return text[:200]


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _out(row: NotebookConceptMasteryTable) -> ConceptMastery:
    return ConceptMastery(
        concept_key=row.concept_key,
        term=row.term,
        status=row.status,  # type: ignore[arg-type]
        attempts=row.attempts,
        mastered_count=row.mastered_count,
        review_count=row.review_count,
        last_source=row.last_source,
        last_note_id=row.last_note_id,
        last_seen=row.last_seen,
    )


class MasteryService:
    def __init__(self, session: Session) -> None:
        self.session = session

    def _rows(self, notebook_id: str) -> list[NotebookConceptMasteryTable]:
        NotebookService(self.session)._conversation(notebook_id)
        statement = select(NotebookConceptMasteryTable).where(NotebookConceptMasteryTable.conversation_id == notebook_id)
        return list(self.session.exec(statement).all())

    def list(self, notebook_id: str) -> list[ConceptMastery]:
        rows = sorted(self._rows(notebook_id), key=lambda row: row.last_seen, reverse=True)
        return [_out(row) for row in rows]

    def record(self, notebook_id: str, *, term: str, status: str, source: str, note_id: str | None = None) -> ConceptMastery:
        key = concept_key(term)
        if not key:
            raise ValueError("EMPTY_CONCEPT")
        rows = {row.concept_key: row for row in self._rows(notebook_id)}
        now = _utcnow()
        row = rows.get(key)
        if row is None:
            row = NotebookConceptMasteryTable(
                id=uuid.uuid4().hex, conversation_id=notebook_id, concept_key=key, term=term[:200], created_at=now
            )
        row.term = term[:200]
        row.status = status
        row.attempts += 1
        if status == "mastered":
            row.mastered_count += 1
        else:
            row.review_count += 1
        row.last_source = source
        row.last_note_id = note_id
        row.last_seen = now
        row.updated_at = now
        self.session.add(row)
        self.session.commit()
        self.session.refresh(row)
        return _out(row)

    def reset(self, notebook_id: str, terms: list[str]) -> int:
        """Forget the given concepts (all of them when ``terms`` is empty)."""
        keys = {concept_key(term) for term in terms}
        count = 0
        for row in self._rows(notebook_id):
            if not keys or row.concept_key in keys:
                self.session.delete(row)
                count += 1
        self.session.commit()
        return count

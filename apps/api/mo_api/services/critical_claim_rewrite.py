"""Enforce mode: one bounded rewrite round for critical claims the ledger did not support.

Pure helpers; the pipeline owns the paid stage. A rewrite replaces exactly one sentence,
keyed by its server sentence text/id, and may only use numbers that appear in that claim's
own evidence. Critical rules are unchanged: the rewritten sentence is re-judged and must be
supported to publish. Turning an unsupported number into "现有资料未报告……" is allowed.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from typing import Literal

from pydantic import BaseModel, Field

from .reader_report_evidence import iter_numeric_mentions

MAX_ITEMS = 12
MAX_EVIDENCE = 4
_SENTENCE_END = re.compile(r"[。！？!?]")
_NUMBER = re.compile(r"(?<![\w.])\d+(?:\.\d+)?(?![\w.])")


class CriticalRewriteItem(BaseModel):
    index: int = Field(ge=0)
    action: Literal["rewrite", "not_reported"] = "rewrite"
    text: str = Field(min_length=1, max_length=300)


class CriticalRewriteResponse(BaseModel):
    items: list[CriticalRewriteItem] = Field(default_factory=list, max_length=MAX_ITEMS)


def rewrite_targets(claims: Sequence, verdicts: Mapping[str, str]) -> list:
    """Critical narrative sentences judged insufficient or contradicted (table claims excluded)."""
    return [
        claim for claim in claims
        if claim.criticality == "critical"
        and not str(claim.kind).startswith("table_")  # source_attributed_claim etc. are narrative too
        and verdicts.get(claim.claim_key) in {"insufficient", "contradicted"}
    ][:MAX_ITEMS]


def claim_evidence(targets: Sequence, links: Sequence, evidence_text: Mapping[str, str]) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for claim in targets:
        ids = list(dict.fromkeys(l.evidence_id for l in links if l.claim_key == claim.claim_key))
        out[claim.claim_key] = [evidence_text[i][:800] for i in ids if evidence_text.get(i)][:MAX_EVIDENCE]
    return out


def rewrite_payload(targets: Sequence, evidence: Mapping[str, list[str]], verdicts: Mapping[str, str]) -> dict:
    return {"items": [
        {"index": i, "section": claim.section_key, "sentence": claim.text,
         "verdict": verdicts.get(claim.claim_key), "evidence": evidence.get(claim.claim_key, [])}
        for i, claim in enumerate(targets)
    ]}


def _numbers(text: str) -> set[str]:
    grammar = {v for v, u, _ in iter_numeric_mentions(text) if u not in {"year", "version"}}
    return grammar | set(_NUMBER.findall(text))


def acceptable(old: str, new: str, evidence: Sequence[str]) -> bool:
    """One sentence, changed, and every number in it is present in this claim's evidence."""
    new = new.strip()
    if not new or new == old.strip():
        return False
    if len(_SENTENCE_END.findall(new.rstrip("。！？!?"))) > 0:
        return False
    source = " ".join(evidence)
    return all(number in source for number in _numbers(new))


def _with_end(text: str, old: str) -> str:
    text = text.strip()
    end = old.strip()[-1:] if old.strip()[-1:] in "。！？!?" else ""
    if end and text[-1:] not in "。！？!?":
        text += end
    return text


def apply_rewrites(drafts: Mapping, targets: Sequence, response: CriticalRewriteResponse,
                   evidence: Mapping[str, list[str]]) -> tuple[dict, list[str]]:
    """Replace accepted sentences in place; returns (drafts, rewritten new texts)."""
    from .reader_report_validation import bind_narrative_draft_fingerprints

    updated = dict(drafts)
    rewritten: list[str] = []
    for item in response.items:
        if item.index >= len(targets):
            continue
        claim = targets[item.index]
        draft = updated.get(claim.section_key)
        if draft is None or not acceptable(claim.text, item.text, evidence.get(claim.claim_key, [])):
            continue
        new_text = _with_end(item.text, claim.text)
        candidate = _replace_sentence(draft, claim.text, new_text)
        if candidate is None:
            continue
        try:
            candidate = bind_narrative_draft_fingerprints(candidate)
        except (ValueError, Exception):  # noqa: BLE001 - a rejected patch keeps the old sentence
            continue
        updated[claim.section_key] = candidate
        rewritten.append(new_text)
    return updated, rewritten


def _replace_sentence(draft, old: str, new: str):
    matches = [a for a in draft.sentence_annotations if a.text == old]
    if len(matches) != 1:
        return None
    data = draft.model_dump(mode="python")

    def swap(value: str) -> str | None:
        return value.replace(old, new, 1) if value.count(old) == 1 else None

    done = False
    for field in ("lead", "title"):
        if not done and isinstance(data.get(field), str) and old in data[field]:
            replaced = swap(data[field])
            if replaced is None:
                return None
            data[field], done = replaced, True
    if not done:
        for paragraph in data.get("paragraphs", []):
            if old in paragraph["text"]:
                replaced = swap(paragraph["text"])
                if replaced is None:
                    return None
                paragraph["text"], done = replaced, True
                break
    if not done:
        for field in ("teaching_examples", "misconception_corrections", "project_implications",
                      "limitations", "follow_up_questions"):
            values = data.get(field) or []
            for index, value in enumerate(values):
                if old in value:
                    replaced = swap(value)
                    if replaced is None:
                        return None
                    values[index], done = replaced, True
                    break
            if done:
                break
    if not done:
        return None
    for annotation in data["sentence_annotations"]:
        if annotation["text"] == old:
            annotation["text"] = new
    try:
        return type(draft).model_validate(data)
    except Exception:  # noqa: BLE001
        return None


def demote_table(table, claims: Sequence, verdicts: Mapping[str, str]):
    """Unsupported critical table claims: the metric becomes '未报告', the scenario is dropped.

    Removing an unsupported number is legitimate under D5/M6 (a not_reported cell is not a gap).
    Returns (table, changes).
    """
    from ..models.method_comparison import cell_claim_key
    from .method_comparison_ledger import table_claims

    if table is None:
        return table, 0
    bad = {
        c.claim_key for c in claims
        if c.criticality == "critical" and c.kind in {"table_cell", "table_scenario"}
        and verdicts.get(c.claim_key) in {"insufficient", "contradicted"}
    }
    if not bad:
        return table, 0
    changes = 0
    rows = []
    for row in table.rows:
        row = row.model_copy(deep=True)
        cells = []
        for cell in row.cells:
            # only filled cells whose number the judge did not accept; a gap cell keeps blocking (M6)
            if cell.source == "model" and cell.status == "filled" and cell_claim_key(row, cell) in bad:
                cell = cell.model_copy(update={"status": "not_reported", "value": "", "evidence_ids": [], "conditions": None})
                changes += 1
            cells.append(cell)
        row.cells = cells
        rows.append(row)
    scenario_claims = [c for c in table_claims(table)[0] if c.kind == "table_scenario"]
    keep = []
    for scenario, claim in zip(table.scenarios, scenario_claims):
        if claim.claim_key in bad:
            changes += 1
        else:
            keep.append(scenario)
    return table.model_copy(update={"rows": rows, "scenarios": keep}), changes

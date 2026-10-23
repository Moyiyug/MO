"""Write-first, cite-after report flow (2026-10-12 redesign).

The model writes free Chinese prose with short ``[E#]`` markers; everything after
that is server-owned and deterministic:

* ``reference_catalog``   numbers the section's allowed support rows as E1..En
* ``parse_section``       splits prose into sentences and reads their markers
* ``materialize``         builds the canonical ``NarrativeSectionDraft`` (ids/anchors)
* ``dedupe_docs``         drops near-duplicate sentences across the report
* ``remediate``           per-sentence: keep / mark 待核实 / drop (never a rewrite)
* ``decide``              support rate -> reader_ready / with_gaps / blocked

No function here calls a model. A missing or unknown marker is never a failure:
the sentence simply carries no support and is remediated like any other gap.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field

from ..models.reader_report import (
    NarrativeAnchorBinding,
    NarrativeClaimAnchor,
    NarrativeParagraph,
    NarrativeSectionDraft,
    NarrativeSentence,
    NarrativeSentenceField,
    NarrativeSentenceKind,
)
from .evidence_gate import GateDecision
from .reader_report_validation import split_narrative_sentences
from .report_dedupe import near_duplicate
from .sentence_units import sentence_units

MARKER_RE = re.compile(r"\[(?:E\d+|T)(?:\s*[,，]\s*(?:E\d+|T))*\]")
_REF_RE = re.compile(r"E\d+|T")
_MOVE_RE = re.compile(r"([。！？；!?;])\s*((?:\[(?:E\d+|T)(?:\s*[,，]\s*(?:E\d+|T))*\]\s*)+)")
PENDING_MARK = "（待核实）"
_LIST_FIELDS = (
    ("teaching_examples", NarrativeSentenceField.TEACHING_EXAMPLE, NarrativeSentenceKind.TEACHING),
    ("misconception_corrections", NarrativeSentenceField.MISCONCEPTION_CORRECTION, NarrativeSentenceKind.TEACHING),
    ("project_implications", NarrativeSentenceField.PROJECT_IMPLICATION, NarrativeSentenceKind.TEACHING),
    ("limitations", NarrativeSentenceField.LIMITATION, NarrativeSentenceKind.LIMITATION),
    ("follow_up_questions", NarrativeSentenceField.FOLLOW_UP_QUESTION, NarrativeSentenceKind.QUESTION),
)
# Fields whose unmarked sentences are claims (need evidence); list fields are
# teaching/limitation/question by construction and never need evidence.
_CLAIM_FIELDS = {NarrativeSentenceField.LEAD, NarrativeSentenceField.PARAGRAPH}


# ---------------------------------------------------------------- catalog
def reference_catalog(rows: Sequence[Mapping[str, object]]) -> dict[str, dict[str, object]]:
    """E1..En -> support row (claim_id, evidence_ids, label, relationship, topic)."""
    return {f"E{index}": dict(row) for index, row in enumerate(rows, start=1)}


def prompt_catalog(
    catalog: Mapping[str, Mapping[str, object]],
    evidence_text: Mapping[str, str] | None = None,
    *,
    excerpt_chars: int = 400,
) -> list[dict[str, object]]:
    """What the model sees: short ref, topic, label and short excerpts. Internal ids stay server-side."""
    evidence_text = evidence_text or {}
    return [
        {
            "ref": ref,
            "topic": row.get("topic"),
            "label": row.get("label"),
            "is_gap": row.get("relationship") == "gap",
            "excerpts": [
                str(evidence_text[eid])[:excerpt_chars]
                for eid in list(row.get("evidence_ids") or [])[:2]
                if eid in evidence_text
            ],
        }
        for ref, row in catalog.items()
    ]


# ---------------------------------------------------------------- parsing
@dataclass
class Sentence:
    text: str
    refs: list[str] = field(default_factory=list)
    teaching: bool = False
    pending: bool = False

    @property
    def rendered(self) -> str:
        if not self.pending:
            return self.text
        return _with_pending_mark(self.text)


@dataclass
class Block:
    field: NarrativeSentenceField
    key: str | None
    sentences: list[Sentence]

    def text(self) -> str:
        return "".join(s.rendered for s in self.sentences).strip()


@dataclass
class SectionDoc:
    section_key: str
    blocks: list[Block]
    glossary: list[dict[str, str]] = field(default_factory=list)
    key_takeaway: str | None = None


def _with_pending_mark(text: str) -> str:
    match = re.search(r"[。！？；.!?;]\s*$", text)
    if match:
        return text[: match.start()] + PENDING_MARK + text[match.start():]
    return text + PENDING_MARK


def _split_marked(text: str) -> list[Sentence]:
    normalized = _MOVE_RE.sub(lambda m: m.group(2).strip() + m.group(1), text or "")
    out: list[Sentence] = []
    for raw in split_narrative_sentences(normalized):
        refs = [ref for marker in MARKER_RE.findall(raw) for ref in _REF_RE.findall(marker)]
        clean = re.sub(r"\s+([。！？；，,.!?;])", r"\1", MARKER_RE.sub("", raw)).strip()
        if not clean or not re.search(r"\w", clean):
            if out and refs:  # an orphan marker belongs to the previous sentence
                out[-1].refs.extend(r for r in refs if r != "T")
            continue
        out.append(
            Sentence(
                text=clean,
                refs=list(dict.fromkeys(r for r in refs if r != "T")),
                teaching="T" in refs,
            )
        )
    return out


def parse_section(cited, section_key: str) -> SectionDoc:
    """``cited`` is a NarrativeSectionCited (or anything with the same fields)."""
    blocks = [
        Block(NarrativeSentenceField.TITLE, None, [Sentence(MARKER_RE.sub("", cited.title).strip())]),
        Block(NarrativeSentenceField.LEAD, None, _split_marked(cited.lead)),
    ]
    for paragraph in cited.paragraphs:
        blocks.append(Block(NarrativeSentenceField.PARAGRAPH, paragraph.anchor, _split_marked(paragraph.text)))
    for attr, fld, _kind in _LIST_FIELDS:
        for index, value in enumerate(getattr(cited, attr, None) or []):
            blocks.append(Block(fld, str(index), _split_marked(value)))
    glossary = [
        {"term": str(item.term).strip(), "definition": MARKER_RE.sub("", str(item.definition)).strip()}
        for item in (getattr(cited, "glossary", None) or [])
        if str(item.term).strip() and str(item.definition).strip()
    ]
    takeaway = getattr(cited, "key_takeaway", None)
    return SectionDoc(
        section_key=section_key,
        blocks=[b for b in blocks if b.sentences],
        glossary=glossary,
        key_takeaway=MARKER_RE.sub("", takeaway).strip() if takeaway else None,
    )


# ---------------------------------------------------------------- materialize
def _kind(block: Block, sentence: Sentence) -> NarrativeSentenceKind:
    if block.field is NarrativeSentenceField.TITLE:
        return NarrativeSentenceKind.TRANSITION
    if block.field not in _CLAIM_FIELDS:
        return dict((f, k) for _a, f, k in _LIST_FIELDS)[block.field]
    if sentence.teaching and not sentence.refs:
        return NarrativeSentenceKind.TEACHING
    return NarrativeSentenceKind.CLAIM


def _bindings(sentence: Sentence, catalog: Mapping[str, Mapping[str, object]]) -> list[NarrativeAnchorBinding]:
    out: list[NarrativeAnchorBinding] = []
    for ref in sentence.refs:
        row = catalog.get(ref)
        if row is None or not row.get("evidence_ids"):
            continue
        out.append(
            NarrativeAnchorBinding(
                claim_id=str(row["claim_id"]),
                evidence_ids=list(row["evidence_ids"]),
                label=row.get("label") or "pending",
                relationship=row.get("relationship") or "support",
                requires_user_review=bool(row.get("requires_user_review", False)),
            )
        )
    return out[:2]


def materialize(doc: SectionDoc, catalog: Mapping[str, Mapping[str, object]]) -> NarrativeSectionDraft:
    data: dict[str, object] = {
        "section_key": doc.section_key,
        "title": "",
        "lead": "",
        "paragraphs": [],
        **{attr: [] for attr, _f, _k in _LIST_FIELDS},
    }
    ordered: list[tuple[Block, Sentence]] = []
    for block in doc.blocks:
        text = block.text()
        if not text:
            continue
        if block.field is NarrativeSentenceField.TITLE:
            data["title"] = text
        elif block.field is NarrativeSentenceField.LEAD:
            # an over-long lead (facts folded in from hidden chapters) overflows into a paragraph
            head, rest = "", ""
            for sentence in block.sentences:
                if not rest and len(head + sentence.rendered) <= 480:
                    head += sentence.rendered
                else:
                    rest += sentence.rendered
            data["lead"] = head.strip() or text[:480]
            if rest.strip():
                data["paragraphs"].append(NarrativeParagraph(anchor="lead-more", text=rest.strip()))
        elif block.field is NarrativeSentenceField.PARAGRAPH:
            data["paragraphs"].append(NarrativeParagraph(anchor=block.key or "p", text=text))
        else:
            attr = next(a for a, f, _k in _LIST_FIELDS if f is block.field)
            data[attr].append(text)
        ordered.extend((block, s) for s in block.sentences)
    if not data["lead"] and data["paragraphs"]:
        # no lead block (P1 removed template leads): the first paragraph BECOMES the lead
        # instead of being printed twice (lead + same paragraph)
        first_block = next(b for b in doc.blocks if b.field is NarrativeSentenceField.PARAGRAPH and b.text())
        head, rest = "", ""
        for sentence in first_block.sentences:
            if not rest and len(head + sentence.rendered) <= 480:
                head += sentence.rendered
            else:
                rest += sentence.rendered
        if head.strip():
            data["lead"] = head.strip()
            if rest.strip():
                data["paragraphs"][0] = NarrativeParagraph(anchor=data["paragraphs"][0].anchor, text=rest.strip())
            else:
                data["paragraphs"].pop(0)
    if not data["lead"]:
        data["lead"] = data["paragraphs"][0].text if data["paragraphs"] else (data["title"] or "（本节暂无内容）")
    data["paragraphs"] = data["paragraphs"][:4]
    for attr, _f, _k in _LIST_FIELDS:
        data[attr] = data[attr][:2]
    bare = NarrativeSectionDraft.model_validate(data)
    by_text: dict[str, tuple[Block, Sentence]] = {}
    for block, sentence in ordered:
        by_text.setdefault(" ".join(sentence.rendered.split()), (block, sentence))
    annotations: list[NarrativeSentence] = []
    anchors: list[NarrativeClaimAnchor] = []
    for unit in sentence_units(bare):
        match = by_text.get(" ".join(unit.text.split()))
        if unit.location.field is NarrativeSentenceField.TITLE:
            kind = NarrativeSentenceKind.TRANSITION
        elif match is None:  # split differently than authored: conservative claim
            kind = (
                NarrativeSentenceKind.CLAIM
                if unit.location.field in _CLAIM_FIELDS
                else dict((f, k) for _a, f, k in _LIST_FIELDS)[unit.location.field]
            )
        else:
            kind = _kind(match[0], match[1])
        annotations.append(NarrativeSentence(location=unit.location, text=unit.text, kind=kind))
        if match is None or kind is not NarrativeSentenceKind.CLAIM:
            continue
        for binding in _bindings(match[1], catalog):
            anchors.append(
                NarrativeClaimAnchor(
                    location=unit.location,
                    paragraph_anchor=(
                        unit.location.paragraph_anchor
                        if unit.location.field is NarrativeSentenceField.PARAGRAPH
                        else None
                    ),
                    sentence_index=unit.location.sentence_index,
                    **binding.model_dump(),
                )
            )
    return NarrativeSectionDraft.model_validate(
        {**bare.model_dump(), "sentence_annotations": annotations, "claim_anchors": anchors[:24]}
    )


# ---------------------------------------------------------------- dedupe
def dedupe_docs(docs: Mapping[str, SectionDoc], order: Sequence[str]) -> list[tuple[str, str]]:
    """Drops later near-duplicates in place; returns (section, text) removed."""
    kept: list[str] = []
    removed: list[tuple[str, str]] = []
    for key in order:
        doc = docs.get(key)
        if doc is None:
            continue
        for block in list(doc.blocks):
            if block.field is NarrativeSentenceField.TITLE:
                continue
            for sentence in list(block.sentences):
                if any(near_duplicate(sentence.text, seen) for seen in kept) and _can_drop(doc, block):
                    block.sentences.remove(sentence)
                    if not block.sentences:
                        doc.blocks.remove(block)
                    removed.append((key, sentence.text))
                    continue
                kept.append(sentence.text)
    return removed


# ---------------------------------------------------------------- remediation
@dataclass(frozen=True)
class Remediation:
    section_key: str
    text: str
    action: str  # "dropped" | "marked"
    reason: str  # "contradicted" | "insufficient"
    critical: bool


def _find(doc: SectionDoc, text: str) -> tuple[Block, Sentence] | None:
    target = " ".join(text.split())
    for block in doc.blocks:
        for sentence in block.sentences:
            if " ".join(sentence.text.split()) == target or " ".join(sentence.rendered.split()) == target:
                return block, sentence
    return None


def _can_drop(doc: SectionDoc, block: Block) -> bool:
    if block.field is NarrativeSentenceField.TITLE:
        return False
    if block.field is NarrativeSentenceField.LEAD:
        return len(block.sentences) > 1
    if block.field is NarrativeSentenceField.PARAGRAPH and len(block.sentences) == 1:
        # keep at least one paragraph in the section
        return sum(1 for b in doc.blocks if b.field is NarrativeSentenceField.PARAGRAPH) > 1
    return True


def remediate(
    docs: Mapping[str, SectionDoc],
    claims: Sequence,
    verdicts: Mapping[str, str],
    *,
    max_gap_ratio: float,
) -> list[Remediation]:
    """Per-sentence, deterministic, no model call.

    * contradicted -> drop (mark 待核实 only when the sentence cannot be removed)
    * critical + insufficient -> drop, else mark
    * non-critical + insufficient -> mark 待核实; if the marked share would exceed
      ``max_gap_ratio`` the uncited ones are dropped first.
    """
    actions: list[Remediation] = []
    marked: list[tuple[SectionDoc, Block, Sentence, object]] = []
    total = len(claims)
    for claim in claims:
        verdict = str(verdicts.get(claim.claim_key, "insufficient")).split(".")[-1].lower()
        if verdict == "supported":
            continue
        doc = docs.get(claim.section_key)
        if doc is None:
            continue
        found = _find(doc, claim.text)
        if found is None:
            continue
        block, sentence = found
        critical = claim.criticality == "critical"
        if (verdict == "contradicted" or critical) and _can_drop(doc, block):
            block.sentences.remove(sentence)
            doc.blocks = [b for b in doc.blocks if b.sentences]
            actions.append(Remediation(claim.section_key, sentence.text, "dropped", verdict, critical))
            continue
        sentence.pending = True
        marked.append((doc, block, sentence, claim))
        actions.append(Remediation(claim.section_key, sentence.text, "marked", verdict, critical))
    # keep the published gap share under the template cap: drop uncited marks first
    remaining = total - sum(1 for a in actions if a.action == "dropped")
    marked.sort(key=lambda item: (bool(item[2].refs), item[3].criticality == "critical"))
    for doc, block, sentence, claim in marked:
        gaps = sum(1 for a in actions if a.action == "marked")
        if remaining <= 0 or gaps / remaining <= max_gap_ratio:
            break
        if sentence not in block.sentences or not _can_drop(doc, block):
            continue
        block.sentences.remove(sentence)
        doc.blocks = [b for b in doc.blocks if b.sentences]
        remaining -= 1
        actions = [
            Remediation(a.section_key, a.text, "dropped", a.reason, a.critical)
            if a.text == sentence.text and a.section_key == claim.section_key and a.action == "marked"
            else a
            for a in actions
        ]
    return actions


# ---------------------------------------------------------------- decision
def support_rate(claims: Sequence, verdicts: Mapping[str, str]) -> float:
    if not claims:
        return 0.0
    ok = sum(1 for c in claims if str(verdicts.get(c.claim_key)).split(".")[-1].lower() == "supported")
    return ok / len(claims)


def decide(
    claims: Sequence,
    verdicts: Mapping[str, str],
    *,
    max_gap_ratio: float,
    min_support_rate: float,
) -> GateDecision:
    """Publication level from the *published* claims (after remediation).

    A single unsupported sentence never blocks: it is already dropped or marked.
    Blocked only when the report as a whole is not trustworthy enough.
    """
    def ok(c) -> bool:
        return str(verdicts.get(c.claim_key)).split(".")[-1].lower() == "supported"

    gaps = tuple(
        {
            "claim_key": c.claim_key,
            "section_key": c.section_key,
            "sentence_id": c.sentence_id,
            "verdict": str(verdicts.get(c.claim_key)).split(".")[-1].lower(),
        }
        for c in claims
        if not ok(c)
    )
    if not claims:
        return GateDecision(False, "blocked", ("WRITE_FIRST_NO_CLAIMS",))
    if not any(ok(c) for c in claims if c.section_key == "conclusion"):
        return GateDecision(False, "blocked", ("WRITE_FIRST_CONCLUSION_UNSUPPORTED",), gaps)
    rate = support_rate(claims, verdicts)
    if rate < min_support_rate:
        return GateDecision(False, "blocked", ("WRITE_FIRST_SUPPORT_RATE_LOW",), gaps)
    if not gaps:
        return GateDecision(True, "reader_ready")
    if len(gaps) / len(claims) > max_gap_ratio:
        return GateDecision(False, "blocked", ("EVIDENCE_LEDGER_GAP_RATIO_EXCEEDED",), gaps)
    return GateDecision(True, "reader_ready_with_gaps", (), gaps)


# ---------------------------------------------------------------- quick read
def quick_read(
    docs: Mapping[str, SectionDoc],
    order: Sequence[str],
    *,
    scenarios: Sequence[Mapping[str, str]] = (),
) -> dict[str, object]:
    """Deterministic "速读" block: TL;DR, key takeaways, decision guide, glossary."""
    conclusion = docs.get("conclusion")
    tldr = ""
    if conclusion is not None:
        lead = next((b for b in conclusion.blocks if b.field is NarrativeSentenceField.LEAD), None)
        tldr = lead.text() if lead else ""
    takeaways: list[str] = []
    for key in order:
        doc = docs.get(key)
        if doc and doc.key_takeaway and not any(near_duplicate(doc.key_takeaway, t) for t in takeaways):
            takeaways.append(doc.key_takeaway)
    glossary: list[dict[str, str]] = []
    seen: set[str] = set()
    for key in order:
        doc = docs.get(key)
        for item in (doc.glossary if doc else []):
            term = item["term"].lower()
            if term in seen:
                continue
            seen.add(term)
            glossary.append(item)
    return {
        "tldr": tldr,
        "key_takeaways": takeaways[:5],
        "decision_guide": [dict(s) for s in scenarios][:4],
        "glossary": glossary[:8],
    }


# ---------------------------------------------------------------- cost
# DeepSeek flash list price, peak hours (conservative), CNY per 1M tokens (2026-09).
# https://api-docs.deepseek.com/zh-cn/quick_start/pricing
PRICE_INPUT_CNY_PER_M = 2.0
PRICE_OUTPUT_CNY_PER_M = 8.0


def estimate_cost_cny(prompt_tokens: int, completion_tokens: int) -> float:
    return (prompt_tokens * PRICE_INPUT_CNY_PER_M + completion_tokens * PRICE_OUTPUT_CNY_PER_M) / 1_000_000

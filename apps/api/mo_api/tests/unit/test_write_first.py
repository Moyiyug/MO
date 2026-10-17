"""write_first (2026-10-12): pure server-side parsing, ids, dedupe, remediation, decision."""

from __future__ import annotations

from types import SimpleNamespace

from mo_api.models.reader_report import NarrativeSectionCited, NarrativeSentenceKind
from mo_api.services import write_first as wf
from mo_api.services.evidence_ledger import extract_claims

CATALOG_ROWS = [
    {"claim_id": "c1", "evidence_ids": ["e1"], "label": "fact", "relationship": "support",
     "requires_user_review": False, "topic": "hnswlib recall"},
    {"claim_id": "c2", "evidence_ids": ["e2"], "label": "fact", "relationship": "support",
     "requires_user_review": False, "topic": "annoy trees"},
]


def _cited(**over):
    data = {
        "section_key": "method_comparison",
        "title": "两种方法怎么选",
        "lead": "hnswlib 召回率更高[E1]。可以把它理解为分层高速路网[T]。",
        "paragraphs": [
            {"anchor": "p1", "text": "hnswlib 在 n_cands=800 时召回率为 0.991[E1]。Annoy 使用多棵随机投影树。[E2]"},
            {"anchor": "p2", "text": "Annoy 适合低维向量[E9]。这一句没有引用。"},
        ],
        "limitations": ["现有资料没有给出内存数据。"],
        "key_takeaway": "要高召回选 hnswlib。",
        "glossary": [{"term": "召回率", "definition": "找回真正近邻的比例[E1]。"}],
    }
    data.update(over)
    return NarrativeSectionCited.model_validate(data)


def test_parse_reads_markers_and_strips_them():
    doc = wf.parse_section(_cited(), "method_comparison")
    lead = doc.blocks[1]
    assert [s.text for s in lead.sentences] == ["hnswlib 召回率更高。", "可以把它理解为分层高速路网。"]
    assert lead.sentences[0].refs == ["E1"] and lead.sentences[1].teaching
    p1 = doc.blocks[2]
    # marker after the full stop still belongs to that sentence
    assert p1.sentences[1].refs == ["E2"]
    assert all("[" not in s.text for b in doc.blocks for s in b.sentences)
    assert doc.glossary == [{"term": "召回率", "definition": "找回真正近邻的比例。"}]
    assert doc.key_takeaway == "要高召回选 hnswlib。"


def test_materialize_binds_known_refs_and_ignores_unknown():
    catalog = wf.reference_catalog(CATALOG_ROWS)
    draft = wf.materialize(wf.parse_section(_cited(), "method_comparison"), catalog)
    kinds = {a.text: a.kind for a in draft.sentence_annotations}
    assert kinds["可以把它理解为分层高速路网。"] is NarrativeSentenceKind.TEACHING
    assert kinds["现有资料没有给出内存数据。"] is NarrativeSentenceKind.LIMITATION
    bound = {a.claim_id for a in draft.claim_anchors}
    assert bound == {"c1", "c2"}  # E9 is unknown -> no anchor, never an error
    claims, links = extract_claims({"method_comparison": draft})
    texts = {c.text for c in claims}
    assert "这一句没有引用。" in texts and "Annoy 适合低维向量。" in texts
    assert {l.evidence_id for l in links} == {"e1", "e2"}


def test_forgiving_shape_trims_instead_of_failing():
    cited = _cited(
        paragraphs=[{"anchor": "p", "text": f"第{i}段[E1]。"} for i in range(6)],
        limitations="单个字符串也接受。",
        glossary=[{"term": "a", "definition": "b"}] * 6,
    )
    assert len(cited.paragraphs) == 4
    assert len({p.anchor for p in cited.paragraphs}) == 4
    assert cited.limitations == ["单个字符串也接受。"]
    assert len(cited.glossary) == 4


def test_dedupe_drops_cross_section_repeats():
    a = wf.parse_section(_cited(section_key="conclusion"), "conclusion")
    b = wf.parse_section(_cited(), "method_comparison")
    removed = wf.dedupe_docs({"conclusion": a, "method_comparison": b}, ["conclusion", "method_comparison"])
    assert removed and all(key == "method_comparison" for key, _ in removed)
    # the second section keeps a title, a lead and at least one paragraph
    fields = {blk.field.value for blk in b.blocks}
    assert {"title", "lead", "paragraph"} <= fields


def _claim(section, text, critical=False):
    return SimpleNamespace(
        claim_key=f"{section}:{text}", section_key=section, sentence_id="x", text=text,
        criticality="critical" if critical else "non_critical",
    )


def test_remediation_drops_critical_and_marks_noncritical():
    doc = wf.parse_section(_cited(), "method_comparison")
    claims = [
        _claim("method_comparison", "hnswlib 在 n_cands=800 时召回率为 0.991。", critical=True),
        _claim("method_comparison", "这一句没有引用。"),
        _claim("method_comparison", "Annoy 使用多棵随机投影树。"),
    ]
    verdicts = {claims[0].claim_key: "contradicted", claims[1].claim_key: "insufficient",
                claims[2].claim_key: "supported"}
    actions = wf.remediate({"method_comparison": doc}, claims, verdicts, max_gap_ratio=0.9)
    assert [(a.action, a.reason) for a in actions] == [("dropped", "contradicted"), ("marked", "insufficient")]
    rendered = " ".join(s.rendered for b in doc.blocks for s in b.sentences)
    assert "0.991" not in rendered
    assert "这一句没有引用（待核实）。" in rendered


def test_remediation_respects_gap_cap_by_dropping_uncited_marks():
    doc = wf.parse_section(_cited(), "method_comparison")
    claims = [_claim("method_comparison", "这一句没有引用。"), _claim("method_comparison", "Annoy 适合低维向量。"),
              _claim("method_comparison", "Annoy 使用多棵随机投影树。")]
    verdicts = {claims[0].claim_key: "insufficient", claims[1].claim_key: "insufficient",
                claims[2].claim_key: "supported"}
    actions = wf.remediate({"method_comparison": doc}, claims, verdicts, max_gap_ratio=0.0)
    assert {a.action for a in actions} == {"dropped"}


def test_decision_levels():
    ok = _claim("conclusion", "a")
    gap = _claim("problem_framing", "b")
    assert wf.decide([ok], {ok.claim_key: "supported"}, max_gap_ratio=0.3, min_support_rate=0.5).level == "reader_ready"
    d = wf.decide([ok, gap, _claim("conclusion", "c")],
                  {ok.claim_key: "supported", gap.claim_key: "insufficient", "conclusion:c": "supported"},
                  max_gap_ratio=0.4, min_support_rate=0.5)
    assert d.publish and d.level == "reader_ready_with_gaps" and len(d.gaps) == 1
    blocked = wf.decide([gap], {gap.claim_key: "insufficient"}, max_gap_ratio=0.4, min_support_rate=0.5)
    assert not blocked.publish and blocked.reasons == ("WRITE_FIRST_CONCLUSION_UNSUPPORTED",)


def test_quick_read_and_cost():
    doc = wf.parse_section(_cited(section_key="conclusion"), "conclusion")
    qr = wf.quick_read({"conclusion": doc}, ["conclusion"], scenarios=[{"scenario": "高召回", "choice": "hnswlib", "why": "0.991"}])
    assert qr["tldr"].startswith("hnswlib 召回率更高")
    assert qr["key_takeaways"] == ["要高召回选 hnswlib。"]
    assert qr["glossary"][0]["term"] == "召回率"
    assert qr["decision_guide"][0]["choice"] == "hnswlib"
    assert round(wf.estimate_cost_cny(1_000_000, 100_000), 2) == 2.8


def test_materialize_accepts_many_sentences_in_one_chapter():
    """Regression: a long chapter (17+ sentences) crashed materialize and paused the report."""
    from mo_api.services.write_first import Block, SectionDoc, Sentence, materialize
    from mo_api.models.reader_report import NarrativeSentenceField

    sentences = [Sentence(text=f"第{i}句内容在这里。") for i in range(18)]
    doc = SectionDoc(
        section_key="conclusion",
        blocks=[
            Block(NarrativeSentenceField.TITLE, None, [Sentence(text="标题。")]),
            Block(NarrativeSentenceField.LEAD, None, [Sentence(text="导语。")]),
            Block(NarrativeSentenceField.PARAGRAPH, "p1", sentences[:9]),
            Block(NarrativeSentenceField.PARAGRAPH, "p2", sentences[9:]),
        ],
    )
    draft = materialize(doc, {})
    assert len(draft.sentence_annotations) >= 17

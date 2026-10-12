from __future__ import annotations

from mo_api.models.reader_report import NarrativeParagraph, NarrativeSectionProse
from mo_api.services.report_dedupe import dedupe_drafts, near_duplicate
from mo_api.services.section_support_v3 import SectionSentenceSupport, materialize_v3, prose_draft
from mo_api.services.sentence_units import sentence_units

ANCHOR = {"claim_id": "c1", "evidence_ids": ["e1"], "label": "fact", "relationship": "support"}
REPEAT = "Annoy 的每一次空间划分可以看作聚类数为 2 的 KMeans 过程。"


def _draft(key, paragraph):
    bare = prose_draft(NarrativeSectionProse(section_key=key, title="标题", lead=f"{key} 的导语句子足够长以便比较。",
                                             paragraphs=[NarrativeParagraph(anchor="p1", text=paragraph)]))
    support = SectionSentenceSupport.model_validate({"sentences": [
        {"sentence_id": u.sentence_id, "kind": "claim", "anchors": [ANCHOR]} for u in sentence_units(bare)]})
    return materialize_v3(bare, support)[0]


def test_near_duplicate():
    assert near_duplicate(REPEAT, "Annoy 的每一次空间划分可以看作聚类数为2的 KMeans 过程！")
    assert not near_duplicate(REPEAT, "hnswlib 使用分层可导航小世界图来组织近邻候选点。")
    assert not near_duplicate("短句。", "短句。")


def test_later_repeat_is_removed_and_anchors_follow():
    first = _draft("problem_framing", f"{REPEAT}hnswlib 使用分层图组织候选点集合。")
    second = _draft("research_landscape", f"这是不同的一句关于维护活跃度的说明。{REPEAT}")
    out, removed = dedupe_drafts({"problem_framing": first, "research_landscape": second},
                                 ["problem_framing", "research_landscape"])
    assert removed == [("research_landscape", REPEAT)]
    assert REPEAT in out["problem_framing"].paragraphs[0].text
    kept = out["research_landscape"]
    assert REPEAT not in kept.paragraphs[0].text
    assert len(kept.claim_anchors) == len(kept.sentence_annotations) == 3
    assert all(a.sentence_content_hash for a in kept.claim_anchors)



def test_drop_sentences_removes_exact_sentence():
    from mo_api.services.report_dedupe import drop_sentences

    draft = _draft("conclusion", f"{REPEAT}hnswlib 使用分层图组织候选点集合。")
    out, removed = drop_sentences({"conclusion": draft}, {"conclusion": [REPEAT]})
    assert removed == [("conclusion", REPEAT)]
    assert REPEAT not in out["conclusion"].paragraphs[0].text
    assert len(out["conclusion"].claim_anchors) == len(out["conclusion"].sentence_annotations)


def test_drop_sentences_removes_a_single_sentence_paragraph():
    from mo_api.services.report_dedupe import _remove_from_field

    data = {"lead": "导语。", "paragraphs": [{"anchor": "p1", "text": "甲。"}, {"anchor": "p2", "text": REPEAT}]}
    assert _remove_from_field(data, REPEAT, whole=True)
    assert [p["text"] for p in data["paragraphs"]] == ["甲。"]
    assert not _remove_from_field({"lead": "x", "paragraphs": [{"anchor": "p1", "text": REPEAT}]}, REPEAT)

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


# ---- 2026-10-12 paraphrased boilerplate (owner screenshot v5_3, chapter 6)
from mo_api.services.report_dedupe import collapse_boilerplate  # noqa: E402

_CH6 = [
    "既然现有判断都来自静态推断，那要补上哪些实验才能把话说实？",
    "MO 据此对代码和文档做静态推断，给 hnswlib 的「可复现性」打了 0.70 分（满分一分），这一分数未经实测。",
    "入口和构建脚本齐全，意味着换一台机器从零装起来的路径是明确的。",
    "MO 对代码和文档做静态推断后，给 annoy 的「技术路线清晰度」0.75 分（满分一分），同样未经实测。",
    "MO 对代码和文档做静态推断，给 hnswlib 的「文档完整度」0.60 分（满分一分），这一分数未经实测。",
]


def test_paraphrased_boilerplate_is_said_once_per_chapter():
    out = collapse_boilerplate(_CH6)
    assert out[1] == _CH6[1]  # first full statement kept
    joined = "".join(out[2:])
    assert "静态推断" not in joined
    assert "未经实测" not in joined
    assert "满分一分" not in joined
    assert out[3] == "annoy 的「技术路线清晰度」得 0.75 分。"
    assert out[4] == "hnswlib 的「文档完整度」得 0.60 分。"


def test_boilerplate_collapse_never_drops_numbers_or_sentences():
    out = collapse_boilerplate(_CH6)
    assert len(out) == len(_CH6)
    for before, after in zip(_CH6, out):
        assert sorted(c for c in before if c.isdigit()) == sorted(c for c in after if c.isdigit())


def test_question_lead_does_not_seed_the_hedge():
    out = collapse_boilerplate(_CH6[:2])
    assert out[1] == _CH6[1]


def test_distinct_sentences_are_untouched():
    texts = ["hnswlib 的召回率为 0.991。", "annoy 没有同条件数据，无法判断谁更好。", "需要先补测。"]
    assert collapse_boilerplate(texts) == texts


def test_collapse_keeps_parenthetical_measurements_and_respects_parens() -> None:
    out = collapse_boilerplate([
        "按 MO 对代码和文档的静态推断，hnswlib 的「技术路线清晰度」得分 0.85（满分一分，未经实测）。",
        "按 MO 对代码和文档的静态推断，annoy 的「技术路线清晰度」得分 0.75（满分一分，未经实测）。",
        "annoy：较难（MO 静态评估 0.38）；hnswlib：中等（MO 静态评估 0.41）（MO 静态分析，未经实测）。",
    ])
    assert out[1] == "annoy 的「技术路线清晰度」得分 0.75。"
    assert "0.38" in out[2] and "0.41" in out[2]
    assert all(o.count("（") == o.count("）") for o in out)


def test_collapse_keeps_clause_when_contrast_would_be_orphaned():
    from mo_api.services.report_dedupe import collapse_boilerplate
    t = "把复现难度放在首位时，可以参考 MO 静态推断的评估，但它毕竟不是实测。"
    assert collapse_boilerplate(["这只是 MO 静态推断的评估。", t])[1] == t

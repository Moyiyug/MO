from mo_api.services import final_polish as fp
from mo_api.services.write_first import Block, Sentence, SectionDoc


def test_guard_keeps_numbers_names_and_quotes():
    orig = "hnswlib 在 SIFT1M 上 Recall 为 0.991，QPS 为 881.752。"
    assert fp.preserves_facts(orig, "在 SIFT1M 上，hnswlib 的 Recall 达到 0.991，QPS 为 881.752。")
    assert not fp.preserves_facts(orig, "hnswlib 在 SIFT1M 上 Recall 约 0.99，QPS 为 881.752。")
    assert not fp.preserves_facts(orig, "hnswlib 和 annoy 在 SIFT1M 上 Recall 为 0.991，QPS 为 881.752。")
    assert not fp.preserves_facts("核心概念是「近邻图」。", "核心概念是近邻图结构。")
    assert not fp.preserves_facts(orig, "很快")


def test_apply_polish_rewrites_only_safe_sentences():
    field = None
    doc = SectionDoc("method_overview", [Block(field, None, [
        Sentence("本章介绍 hnswlib 的方法，它用分层图检索近邻。"),
        Sentence("它的 Recall 为 0.991。"),
    ])])
    targets = fp.polish_targets({"method_overview": doc}, ["method_overview"], {}, set())
    resp = fp.FinalPolishResponse.model_validate({"items": [
        {"index": 0, "text": "hnswlib 用分层图来检索近邻。"},
        {"index": 1, "text": "因此它的 Recall 高达 0.99。"},
        {"index": 7, "text": "x"}, "junk",
    ]})
    changed, rejected = fp.apply_polish(targets, resp)
    assert [new for _k, _o, new in changed] == ["hnswlib 用分层图来检索近邻。"]
    assert rejected == 1
    assert doc.blocks[0].sentences[1].text == "它的 Recall 为 0.991。"


def test_titles_are_not_targets_and_chapter_openers_get_transition_request():
    a = SectionDoc("problem_framing", [Block(None, None, [Sentence("问题界定：我们到底要选什么"), Sentence("本章说明要比较哪两个库。")])])
    b = SectionDoc("method_overview", [Block(None, None, [Sentence("本章介绍两个库的核心思路。"), Sentence("annoy 采用 Apache License。")])])
    targets = fp.polish_targets({"problem_framing": a, "method_overview": b}, ["problem_framing", "method_overview"], {}, set())
    assert [s.text for _k, s in targets][0] == "本章说明要比较哪两个库。"
    asks = fp.edit_requests(targets)
    assert "过渡" in asks[1] and "模板" in asks[2]
    assert "edit_request" in fp.polish_payload(targets, {}, "zh")["sentences"][1]

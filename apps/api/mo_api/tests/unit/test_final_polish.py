from mo_api.services import final_polish as fp
from mo_api.services.write_first import Block, Sentence, SectionDoc


def test_guard_keeps_numbers_names_and_quotes():
    orig = "hnswlib 在 SIFT1M 上 Recall 为 0.991，QPS 为 881.752。"
    assert fp.preserves_facts(orig, "SIFT1M 上 hnswlib 的 Recall 0.991，QPS 881.752。")
    # 2026-10-23: the polish may never make a sentence longer
    assert not fp.preserves_facts(orig, "在 SIFT1M 上，hnswlib 的 Recall 达到 0.991，QPS 为 881.752。")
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


def test_titles_are_not_targets_and_no_transition_requests():
    a = SectionDoc("problem_framing", [Block(None, None, [Sentence("问题界定：我们到底要选什么"), Sentence("本章说明要比较哪两个库。")])])
    b = SectionDoc("method_overview", [Block(None, None, [Sentence("本章介绍两个库的核心思路。"), Sentence("annoy 采用 Apache License 2.0。")])])
    targets = fp.polish_targets({"problem_framing": a, "method_overview": b}, ["problem_framing", "method_overview"], {}, set())
    assert [s.text for _k, s in targets][0] == "本章说明要比较哪两个库。"
    asks = fp.edit_requests(targets)
    assert not any("过渡" in ask for ask in asks.values())
    assert "删除" in asks[1] and "删除" not in asks.get(2, "")
    payload = fp.polish_payload(targets, {}, "zh")["sentences"]
    assert payload[1]["concrete"] is False and payload[2]["concrete"] is True


def test_apply_polish_delete_and_merge():
    doc = SectionDoc("m", [Block(None, "p1", [
        Sentence("这意味着选型要看场景。"),
        Sentence("hnswlib 的 Recall 为 0.991。", refs=["E1"]),
        Sentence("它的 QPS 为 881。", refs=["E2"]),
        Sentence("总的来说两者各有所长。", refs=["E3"]),
    ])])
    targets = fp.polish_targets({"m": doc}, ["m"], {}, set())
    resp = fp.FinalPolishResponse.model_validate({"items": [
        {"index": 0, "op": "delete"},
        {"index": 1, "op": "merge", "text": "hnswlib 的 Recall 为 0.991，QPS 为 881。"},
        {"index": 3, "op": "delete"},  # cited: may not be deleted by the polish
    ]})
    changed, rejected = fp.apply_polish(targets, resp, {"m": doc})
    assert [s.text for s in doc.blocks[0].sentences] == ["hnswlib 的 Recall 为 0.991，QPS 为 881。", "总的来说两者各有所长。"]
    assert doc.blocks[0].sentences[0].refs == ["E1", "E2"]
    assert rejected == 1 and ("m", "这意味着选型要看场景。", "") in changed


def test_enforce_concrete_keeps_one_vague_sentence_per_chapter():
    doc = SectionDoc("m", [Block(None, "p1", [
        Sentence("两者都采用模块化设计。"), Sentence("yolov5 的入口是 train.py。"),
        Sentence("这意味着上手更容易。"), Sentence("总的来说差别不大。"),
    ])])
    removed = fp.enforce_concrete({"m": doc}, ["m"])
    assert [s.text for s in doc.blocks[0].sentences] == ["两者都采用模块化设计。", "yolov5 的入口是 train.py。"]
    assert len(removed) == 2


def test_enforce_concrete_drops_repeated_number_and_verify_advice():
    from types import SimpleNamespace as NS
    from mo_api.services import final_polish as fp

    def sent(t):
        return NS(text=t, refs=[])
    lead = NS(field=NS(value="lead"), sentences=[sent("论文报告 YOLOv8x 的 AP 为 53.9%。")])
    para = NS(field=NS(value="paragraph"), sentences=[
        sent("先看一个可检验的数字：YOLOv8x 在 640 像素输入下取得 53.9% AP。另测速度为 3.2 ms。"),
        sent("该分数扣分的原因在于文档与代码耦合紧，验证时可抽查若干接口改动后文档是否同步。"),
        sent("训练使用 300 个 epoch。")])
    docs = {"conclusion": NS(blocks=[lead, para])}
    removed = fp.enforce_concrete(docs, ["conclusion"])
    texts = [s.text for s in para.sentences]
    assert texts[0] == "另测速度为 3.2 ms。"
    assert not any("验证时可" in t for t in texts)
    assert any("53.9%" in r for _, r in removed)

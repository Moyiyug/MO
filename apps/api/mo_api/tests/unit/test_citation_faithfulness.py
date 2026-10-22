"""P1-4: bounded semantic support check for cited sentences."""

from __future__ import annotations

import asyncio
import json

from sqlmodel import Session

from mo_api.services import citation_faithfulness as cf
from mo_api.services.notebook_service import NotebookService
from mo_api.services.notebook_studio import StudioService
from mo_api.storage.agent_repository import AgentRepository
from mo_api.storage.agent_tables import NotebookNoteTable


def test_cited_sentences_prioritise_numbers_and_causality() -> None:
    text = (
        "# 标题\n\n普通描述句子 [S1.1]。由于分层图，查询复杂度降为对数级 [S1.2]。"
        "M 默认值是 16 [S1.3]。\n\n```\ncode [S1.4]\n```\n没有引用的句子。"
    )
    items = cf.cited_sentences(text, limit=2)
    assert [i.refs for i in items] == [["S1.2"], ["S1.3"]]
    assert all("code" not in i.sentence for i in items)


def test_parse_and_apply_marks_unsupported_and_contradicted() -> None:
    text = "A 比 B 快 [S1.1]。C 导致 D [S1.2]。E 成立 [S1.3]。"
    items = cf.cited_sentences(text, limit=10)
    raw = json.dumps({"results": [
        {"id": 1, "verdict": "contradicted", "issue": "reversed", "note": "来源说 B 比 A 快"},
        {"id": 2, "verdict": "unsupported", "issue": "causality", "note": "来源只说相关"},
        {"id": 3, "verdict": "supported"},
    ]})
    results = cf.parse_verdicts(raw, items)
    marked, summary = cf.apply_verdicts(text, results)
    assert marked.count("（待核实）") == 2
    assert marked.index("（待核实）") < marked.index("C 导致")
    assert summary["checked"] == 3 and summary["supported"] == 1
    assert {u["issue"] for u in summary["unsupported"]} == {"reversed", "causality"}


def test_messages_share_the_studio_prefix() -> None:
    items = cf.cited_sentences("A [S1.1]。", limit=4)
    msgs = cf.check_messages("SYS", "CTX", items)
    assert msgs[0] == {"role": "system", "content": "SYS"}
    assert msgs[1]["content"].startswith("来源片段（只能引用这些标签）：\nCTX\n\n")


def test_studio_run_flags_an_unsupported_cited_sentence(engine) -> None:
    with Session(engine) as session:
        nb = AgentRepository(session).create_conversation(title=None)
        NotebookService(session).add_text(nb.id, title="HNSW", text="HNSW 的层数越高，节点越少。增大 M 会提高召回率，但构建更慢。" * 3)

        body = (
            "## 原理\n\nHNSW 的高层节点更少，用于快速定位 [S1.1]。\n\n"
            "增大 M 会降低召回率，同时让构建更快 [S1.1]。\n\n" + "补充说明，" * 60 + "[S1.1]。"
        )

        async def complete(messages):
            return body

        calls: list[str] = []

        async def complete_json(recipe, messages):
            calls.append(recipe)
            if recipe == "notebook.faithcheck":
                assert messages[1]["content"].startswith("来源片段")
                listed = messages[1]["content"]
                ids = [line for line in listed.splitlines() if "降低召回率" in line]
                bad = int(ids[0].split("]")[0].strip("[C"))
                return json.dumps({"results": [{"id": bad, "verdict": "contradicted", "issue": "reversed", "note": "来源说提高召回"}]})
            return "{}"

        note = StudioService(session).start(nb.id, "study_guide", None)
        asyncio.run(StudioService(session).run(note.id, complete, complete_json))
        row = session.get(NotebookNoteTable, note.id)
        session.refresh(row)
    assert row.status == "ready"
    assert "notebook.faithcheck" in calls
    assert "（待核实）" in row.content
    faith = row.meta["faithfulness"]
    assert faith["unsupported"][0]["issue"] == "reversed"
    assert row.meta["quality"]["unsupported_claims"] == 1


def test_paper_card_support_downgrades_reversed_field_and_misattributed_number() -> None:
    from mo_api.models.paper import CardField, KeyNumber, PaperCard
    from mo_api.services.papers.support import check_card_support

    card = PaperCard(
        paper_key="k", title="T", url="https://arxiv.org/abs/1", fulltext_kind="abstract_only", status="extracted",
        problem=CardField(text="现有方法召回低。", quote="existing methods have low recall", section="Abstract", verified=True),
        method=CardField(text="增大 M 降低召回。", quote="larger M improves recall", section="3", verified=True),
        key_numbers=[KeyNumber(metric="recall@10", value="0.95", setting="", quote="ours reaches 0.95 recall@10", verified=True),
                     KeyNumber(metric="QPS", value="0.95", setting="", quote="ours reaches 0.95 recall@10", verified=True)],
    )

    async def complete_json(recipe, messages):
        assert recipe == "notebook.faithcheck"
        return json.dumps({"results": [{"id": 2, "verdict": "contradicted", "issue": "reversed"},
                                       {"id": 4, "verdict": "unsupported", "issue": "metric"}]})

    new, summary = asyncio.run(check_card_support(complete_json, card))
    assert new.problem.verified and new.problem.support == "supported"
    assert not new.method.verified and new.method.support == "contradicted"
    assert [n.metric for n in new.key_numbers] == ["recall@10"]
    assert new.status == "partial" and len(summary["flagged"]) == 2


def test_labels_after_the_full_stop_belong_to_the_previous_sentence() -> None:
    text = "### Q：问题？\n它解决的是近似 K 近邻搜索，核心方案是 HNSW。[S1.1][S1.6]\n\n每层连接数保持常数，从而得到对数级路由。 [S1.22]"
    items = cf.cited_sentences(text)
    assert [i.refs for i in items] == [["S1.1", "S1.6"], ["S1.22"]]
    assert items[0].sentence.startswith("它解决的是")


def test_hands_on_instructions_are_not_checked():
    from mo_api.services.citation_faithfulness import cited_sentences, is_instruction

    text = (
        "- hnswlib/hnswalg.h:363–374：在这里打印三个分支各自被走过的次数 [S1.12]。\n"
        "- **验证**：加断点观察 ef 的变化 [S1.3]。\n"
        "上层搜索的 ef 固定为 1，因此是纯贪心 [S2.35]。\n"
    )
    assert is_instruction("- hnswlib/hnswalg.h:363–374：在这里打印三个分支各自被走过的次数 [S1.12]。")
    sentences = [s.sentence for s in cited_sentences(text)]
    assert len(sentences) == 1 and "纯贪心" in sentences[0]


def test_lenient_mode_marks_only_reversed_metric_or_contradicted():
    from mo_api.services.citation_faithfulness import CitedSentence, PENDING_MARK, Verdict, apply_verdicts

    a = CitedSentence(1, "参数随意组合会又慢又占内存[S2.39]。", ["S2.39"])
    b = CitedSentence(2, "M 越大召回越低[S2.40]。", ["S2.40"])
    text = a.sentence + b.sentence
    out, summary = apply_verdicts(
        text, [Verdict(a, "unsupported", "other"), Verdict(b, "unsupported", "reversed")], lenient=True
    )
    assert PENDING_MARK not in out.split("。")[0]
    assert PENDING_MARK in out.split("。")[1]
    assert [x["refs"] for x in summary["unsupported"]] == [["S2.40"]]
    assert [x["refs"] for x in summary["advisory"]] == [["S2.39"]]
    strict, s2 = apply_verdicts(text, [Verdict(a, "unsupported", "other")])
    assert PENDING_MARK in strict and "advisory" not in s2

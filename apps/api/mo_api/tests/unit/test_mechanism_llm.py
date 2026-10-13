import asyncio
import json

from mo_api.adapters.model_gateway.recipes import get_recipe
from mo_api.adapters.model_gateway.structured import StructuredReply, strict_schema_problems
from mo_api.models.mechanism import CodeLocation
from mo_api.services.mechanism.llm import (
    EXPLAIN_PATH_SCHEMA,
    SUMMARIZE_SCHEMA,
    build_explain_messages,
    explain_path,
    load_prompt,
)
from mo_api.services.mechanism.trace import StepDraft, TracePlan


def test_schemas_are_strict_clean():
    assert strict_schema_problems(EXPLAIN_PATH_SCHEMA) == []
    assert strict_schema_problems(SUMMARIZE_SCHEMA) == []


def test_recipes_registered():
    explain = get_recipe("mechanism.explain_path")
    summary = get_recipe("mechanism.summarize")
    assert explain.max_tokens == 4096
    assert summary.max_tokens == 3072
    assert explain.json_mode is True and summary.json_mode is True


def test_prompt_files_exist_and_mention_rules():
    explain = load_prompt("explain_path.v1.md")
    summary = load_prompt("summarize.v1.md")
    assert "只能解释给出的代码摘录" in explain
    assert "只能引用已经给出的步骤" in summary


def _step(order: int, excerpt: str) -> StepDraft:
    return StepDraft(
        step_id=f"repo:build:{order}",
        order=order,
        phase="build",
        qualname="getRandomLevel" if order == 1 else "other",
        locations=[
            CodeLocation(path="hnswlib/hnswalg.h", start_line=order, end_line=order + 1, language="cpp")
        ],
        excerpt=excerpt,
        callees=[],
        params_candidates=["reverse_size"] if order == 1 else [],
        status="confirmed",
        candidates=[],
        loop=False,
    )


def _plan(*steps: StepDraft) -> TracePlan:
    return TracePlan(
        repo_slug="repo",
        phase="build",
        entry=CodeLocation(path="hnswlib/hnswalg.h", start_line=1, end_line=2, language="cpp"),
        steps=list(steps),
        edges=[],
        uncovered=[],
        files_read=set(),
        functions_traced=len(steps),
    )


def test_messages_only_contain_planned_excerpts():
    plan = _plan(_step(1, "int getRandomLevel(double reverse_size) { return 1; }"))
    messages = build_explain_messages(plan, topic="hnsw", repo_name="hnswlib", map_excerpt="hnswalg.h")
    user = messages[1]["content"]
    assert "hnswlib/hnswalg.h" in user
    assert "getRandomLevel" in user
    assert "not/in/plan.cpp" not in user
    assert "searchKnn" not in user


def test_repair_round_only_failed_steps():
    plan = _plan(
        _step(1, "int getRandomLevel(double reverse_size) { return 1; }"),
        _step(2, "void searchBaseLayer() {}"),
    )
    messages = build_explain_messages(
        plan,
        topic="hnsw",
        repo_name="hnswlib",
        map_excerpt="",
        failed={"repo:build:2": ["what 太长"]},
    )
    payload = json.loads(messages[1]["content"])
    assert [step["step_id"] for step in payload["steps"]] == ["repo:build:2"]
    assert payload["repair"]["repo:build:2"] == ["what 太长"]


def test_truncated_reply_salvages_complete_steps():
    complete = {
        "step_id": "repo:build:1",
        "title": "抽层",
        "what": "抽一个高度",
        "inputs": [],
        "outputs": [],
        "why": "决定新点能连多远",
        "params": [],
        "chosen_candidate": "",
    }
    text = '{"analogy":"像书架","steps":[' + json.dumps(complete, ensure_ascii=False) + ',{"step_id":"repo:build:2","title":"被截'
    reply = StructuredReply(text=text, finish_reason="length", mode="json_object")

    class _Gateway:
        async def complete_recipe_structured(self, recipe_id, messages, **kwargs):
            assert recipe_id == "mechanism.explain_path"
            return reply

    plan = _plan(_step(1, "int getRandomLevel(double reverse_size) { return 1; }"))
    result = asyncio.run(
        explain_path(_Gateway(), plan, topic="hnsw", repo_name="hnswlib", map_excerpt="")
    )
    assert list(result.by_step) == ["repo:build:1"]
    assert result.analogy == "像书架"
    assert result.finish_reason == "length"
    assert result.usage.prompt == 0 and result.usage.completion == 0


def test_low_value_call_only_steps_are_folded():
    from mo_api.models.mechanism import CodeLocation, MechanismEdge, MechanismStep
    from mo_api.services.mechanism.validate import prune_low_value_steps

    def st(i, what, why="", status="confirmed"):
        return MechanismStep(step_id=f"r:build:{i}", order=i, phase="build", title=f"t{i}", what=what, why=why,
                             locations=[CodeLocation(path=f"a{i}.cpp", start_line=1, end_line=2, language="cpp")],
                             status=status)

    steps = [
        st(1, "调用 `foo` 被调用。", status="template"),
        st(2, "把每个新向量随机分配到若干层，并在每层连接最近邻。", "分层让查询从粗到细，减少比较次数。"),
        st(3, "`bar` 在这一步被调用。"),
        st(4, "从顶层入口贪心下降，到底层用 ef 宽度做精细搜索。", "ef 控制召回与速度的取舍。"),
    ]
    edges = [MechanismEdge(source=f"r:build:{i}", target=f"r:build:{i+1}") for i in range(1, 4)]
    kept, new_edges = prune_low_value_steps(steps, edges)
    assert [s.step_id for s in kept] == ["r:build:2", "r:build:4"]
    assert [s.order for s in kept] == [1, 2]
    assert any(loc.path == "a1.cpp" for loc in kept[0].locations)
    assert any(loc.path == "a3.cpp" for loc in kept[0].locations)
    assert [(e.source, e.target) for e in new_edges] == [("r:build:2", "r:build:4")]

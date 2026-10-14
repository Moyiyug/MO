from mo_api.models.mechanism import CodeLocation, TokenUsage
from mo_api.services.mechanism.llm import ExplainResult
from mo_api.services.mechanism.symbols import Definition, SymbolIndex
from mo_api.services.mechanism.trace import StepDraft, TracePlan
from mo_api.services.mechanism.validate import (
    assemble_path,
    clean_params,
    template_share,
    validate_summary,
)


def _location(path: str = "pkg/build.py", start: int = 4, end: int = 9) -> CodeLocation:
    return CodeLocation(path=path, start_line=start, end_line=end, language="python")


def _draft(
    order: int,
    *,
    qualname: str = "pkg.build",
    status: str = "confirmed",
    excerpt: str = "return None",
    params: list[str] | None = None,
    candidates: list[str] | None = None,
    locations: list[CodeLocation] | None = None,
) -> StepDraft:
    return StepDraft(
        step_id=f"repo:build:{order}",
        order=order,
        phase="build",
        qualname=qualname,
        locations=locations or [_location()],
        excerpt=excerpt,
        callees=[],
        params_candidates=list(params or []),
        status=status,  # type: ignore[arg-type]
        candidates=list(candidates or []),
        loop=False,
    )


def _plan(*steps: StepDraft) -> TracePlan:
    return TracePlan(
        repo_slug="repo",
        phase="build",
        entry=_location(start=1, end=2),
        steps=list(steps),
        edges=[],
        uncovered=[],
        files_read=set(),
        functions_traced=len(steps),
    )


def _raw(step_id: str, **overrides: object) -> dict:
    raw: dict = {
        "step_id": step_id,
        "title": "决定层数",
        "what": "调用已知函数来决定新点放在哪一层。",
        "inputs": ["新点"],
        "outputs": ["层号"],
        "why": "因为要先决定层数",
        "params": [],
        "chosen_candidate": "",
    }
    raw.update(overrides)
    return raw


def _explain(by_step: dict[str, dict], analogy: str | None = None) -> ExplainResult:
    return ExplainResult(
        by_step=by_step,
        analogy=analogy,
        finish_reason="stop",
        usage=TokenUsage(),
    )


def _index(*definitions: Definition) -> SymbolIndex:
    by_name: dict[str, list[Definition]] = {}
    for item in definitions:
        by_name.setdefault(item.name, []).append(item)
    return SymbolIndex(definitions=list(definitions), references=[], by_name=by_name)


def _definition(name: str, qualname: str, path: str, start: int, end: int) -> Definition:
    return Definition(
        name=name,
        qualname=qualname,
        kind="function",
        path=path,
        start_line=start,
        end_line=end,
        signature=f"void {name}()",
        language="cpp",
    )


def test_good_step_passes():
    draft = _draft(1, params=["ef"])
    raw = _raw(draft.step_id, params=["ef"])
    path, failures = assemble_path(
        _plan(draft),
        _explain({draft.step_id: raw}, analogy="像把书放进多层书架"),
        None,
        _index(),
        title="建索引",
    )
    assert failures == {}
    assert path.title == "建索引"
    assert path.analogy == "像把书放进多层书架"
    step = path.steps[0]
    assert step.status == "confirmed"
    assert step.title == "决定层数"
    assert step.what == raw["what"]
    assert step.why == raw["why"]
    assert step.params == ["ef"]
    assert step.note is None
    assert step.locations == draft.locations


def test_invented_identifier_falls_back():
    good = _draft(1)
    bad = _draft(2, qualname="hnswlib.HierarchicalNSW.addPoint")
    bad_raw = _raw(bad.step_id, what="这里调用了 `fooBar` 来写入。")
    path, failures = assemble_path(
        _plan(good, bad),
        _explain({good.step_id: _raw(good.step_id), bad.step_id: bad_raw}),
        None,
        _index(),
        title="建索引",
    )
    assert list(failures) == [bad.step_id]
    assert "unknown_ident:fooBar" in failures[bad.step_id]
    assert path.steps[0].status == "confirmed"
    assert path.steps[0].title == "决定层数"
    assert path.steps[1].status == "template"
    assert path.steps[1].title == "调用 addPoint"
    assert path.steps[1].what == (
        "`hnswlib.HierarchicalNSW.addPoint`（pkg/build.py 第 4–9 行）在这一步被调用。"
    )
    assert path.steps[1].inputs == []
    assert path.steps[1].outputs == []
    assert path.steps[1].why == ""


def test_number_not_in_excerpt_rejected():
    bad = _draft(1, excerpt="int level = 1;")
    good = _draft(2, excerpt="return None")
    path, failures = assemble_path(
        _plan(bad, good),
        _explain(
            {
                bad.step_id: _raw(bad.step_id, what="上限是 32 层。"),
                good.step_id: _raw(good.step_id),
            },
            analogy="大约 7 层",
        ),
        None,
        _index(),
        title="建索引",
    )
    assert "number" in failures[bad.step_id]
    assert good.step_id not in failures
    assert path.steps[0].status == "template"
    assert path.steps[1].status == "confirmed"
    assert path.analogy is None


def test_absolute_and_english_rejected():
    absolute = _draft(1)
    english = _draft(2)
    path, failures = assemble_path(
        _plan(absolute, english),
        _explain(
            {
                absolute.step_id: _raw(absolute.step_id, why="因为绝对更快一些"),
                english.step_id: _raw(english.step_id, why="this code always works "),
            }
        ),
        None,
        _index(),
        title="建索引",
    )
    assert "absolute" in failures[absolute.step_id]
    assert "english" in failures[english.step_id]
    assert path.steps[0].status == "template"
    assert path.steps[1].status == "template"


def test_repair_round_rescues_step():
    draft = _draft(1)
    repaired = _raw(draft.step_id, title="修复后的层数", why="因为要先决定层数")
    path, failures = assemble_path(
        _plan(draft),
        _explain({draft.step_id: _raw(draft.step_id, why="太短")}),
        _explain({draft.step_id: repaired}),
        _index(),
        title="建索引",
    )
    assert failures[draft.step_id] == ["empty_why"]
    step = path.steps[0]
    assert step.status == "confirmed"
    assert step.title == "修复后的层数"
    assert step.why == "因为要先决定层数"


def test_unconfirmed_stays_unconfirmed_after_choice():
    qualname = "hnswlib.HierarchicalNSW.addPoint"
    native = _location(path="hnswlib/hnswalg.h", start=20, end=40)
    draft = _draft(
        1,
        qualname="Index.addItems",
        status="unconfirmed",
        candidates=[qualname],
        locations=[_location(path="python/bindings.cpp", start=3, end=8)],
    )
    definition = _definition("addPoint", qualname, native.path, native.start_line, native.end_line)
    path, failures = assemble_path(
        _plan(draft),
        _explain(
            {
                draft.step_id: _raw(
                    draft.step_id,
                    what="调用 `addPoint` 写入点。",
                    chosen_candidate=qualname,
                )
            }
        ),
        None,
        _index(definition),
        title="建索引",
    )
    assert failures == {}
    step = path.steps[0]
    assert step.status == "unconfirmed"
    assert step.note == "按名称推断"
    assert step.locations[0].path == "hnswlib/hnswalg.h"
    assert step.locations[0].start_line == 20
    assert step.locations[0].symbol == qualname
    assert step.locations[1].path == "python/bindings.cpp"


def test_params_filtered_to_candidates():
    draft = _draft(1, params=["M", "ef", "extra", "fifth", "sixth"])
    raw_params = ["M", "ef", "M", "nope", "extra", "fifth", "sixth"]
    assert clean_params(raw_params, draft) == ["M", "ef", "extra", "fifth"]
    path, failures = assemble_path(
        _plan(draft),
        _explain({draft.step_id: _raw(draft.step_id, params=raw_params)}),
        None,
        _index(),
        title="建索引",
    )
    assert failures == {}
    assert path.steps[0].params == ["M", "ef", "extra", "fifth"]


def test_summary_drops_items_pointing_to_template_steps():
    good = _draft(1, excerpt="ef = 16", params=["M", "ef"])
    bad = _draft(2)
    path, _failures = assemble_path(
        _plan(good, bad),
        _explain(
            {
                good.step_id: _raw(good.step_id, what="这一步最多看 16 个邻居。"),
                bad.step_id: _raw(bad.step_id, what="这里调用了 `fooBar`。"),
            }
        ),
        None,
        _index(),
        title="建索引",
    )
    assert path.steps[0].status == "confirmed"
    assert path.steps[1].status == "template"
    cards, highlights, misconceptions, one_line = validate_summary(
        {
            "params": [
                {
                    "name": "M",
                    "meaning": "邻居数量",
                    "effect_up": "更准",
                    "effect_down": "更慢",
                    "typical": "16",
                },
                {
                    "name": "ef",
                    "meaning": "搜索宽度",
                    "effect_up": "更全",
                    "effect_down": "更慢",
                    "typical": "99",
                },
                {
                    "name": "ghost",
                    "meaning": "不存在",
                    "effect_up": "无",
                    "effect_down": "无",
                    "typical": None,
                },
            ],
            "highlights": [
                {"title": "层选择", "explanation": "先选层再连边", "step_ids": [good.step_id]},
                {"title": "坏指向", "explanation": "指向模板步骤", "step_ids": [bad.step_id]},
                {
                    "title": "混合",
                    "explanation": "同时指向两边",
                    "step_ids": [good.step_id, bad.step_id],
                },
            ],
            "misconceptions": [
                {"wrong": "层是固定的", "right": "层由随机数决定", "step_ids": [good.step_id]},
                {"wrong": "模板也算", "right": "模板不能当证据", "step_ids": [bad.step_id]},
            ],
            "one_line": "建索引时先选层再连接",
        },
        path.steps,
        {"M", "ef"},
    )
    assert [card.name for card in cards] == ["M", "ef"]
    assert cards[0].typical == "16"
    assert cards[1].typical is None
    assert [item.title for item in highlights] == ["层选择"]
    assert [item.wrong for item in misconceptions] == ["层是固定的"]
    assert one_line == "建索引时先选层再连接"


def test_template_share():
    confirmed = _draft(1)
    templated = _draft(2, qualname="pkg.other")
    path, _failures = assemble_path(
        _plan(confirmed, templated),
        _explain(
            {
                confirmed.step_id: _raw(confirmed.step_id),
                templated.step_id: _raw(templated.step_id, what="调用 `fooBar`。"),
            }
        ),
        None,
        _index(),
        title="建索引",
    )
    assert template_share([path]) == 0.5
    assert template_share([]) == 0.0

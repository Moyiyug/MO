"""Guided learning state machine: plan → teach → check → grade → hint ladder / remediate → advance → done."""

from __future__ import annotations

import asyncio
import json
import re

import pytest
from sqlmodel import Session, select

from mo_api.services.notebook_guided import GuidedError, GuidedService
from mo_api.services.notebook_mastery import MasteryService
from mo_api.services.notebook_service import NotebookService
from mo_api.storage.agent_repository import AgentRepository
from mo_api.tests.unit.test_notebook_repo_studio import REPO, _loader, _seed


class FakeTutor:
    """Answers each phase prompt with JSON that cites a label taken from the prompt itself."""

    def __init__(self) -> None:
        self.calls: list[str] = []
        self.verdicts: list[dict] = []
        self.uncited_lessons = 0

    async def __call__(self, recipe: str, messages: list[dict]) -> str:
        prompt = messages[-1]["content"] if messages[-1]["role"] == "user" else messages[1]["content"]
        ref = (re.findall(r"\[(S\d+\.\d+)\]", messages[1]["content"]) or ["S1.1"])[0]
        code = re.search(r"\[(S\d+\.\d+)\]（来源：[^）]*index\.py:", messages[1]["content"])
        ref = code.group(1) if code else ref
        phase = re.search(r"阶段：([A-Z]+)", prompt)
        phase = phase.group(1) if phase else ("PLAN" if "规划" in prompt else "ASIDE")
        self.calls.append(f"{recipe}:{phase}")
        if phase == "PLAN":
            return json.dumps({"steps": [
                {"concept": "`Index.add`", "title": "插入", "objective": "说清 add 做了什么", "anchors": [ref]},
                {"concept": "`graph.link`", "title": "连边", "objective": "说清 link", "anchors": [ref, "S9.9"]},
                {"concept": "`Index.search`", "title": "查询", "objective": "说清 search", "anchors": []},
            ]}, ensure_ascii=False)
        if phase == "TEACH":
            if self.uncited_lessons:
                self.uncited_lessons -= 1
                return json.dumps({"conclusion": "没有引用的结论", "points": ["没有引用"], "code_ref": "", "focus_lines": []}, ensure_ascii=False)
            return json.dumps({"conclusion": f"`add` 先抽层级再连边 [{ref}]", "points": [f"层级决定入口 [{ref}]", "未引用的要点会被丢掉"],
                               "code_ref": ref, "focus_lines": [7, 9], "code_note": "抽层并连边", "details": ""}, ensure_ascii=False)
        if phase == "CHECK":
            return json.dumps({"question": "为什么 `add` 先抽层级？", "kind": "short", "reference_answer": f"SECRET-ANSWER 层级决定从哪层开始连边 [{ref}]",
                               "rubric": ["提到层级"], "misconception": "以为层级是随机无意义的", "refs": [ref]}, ensure_ascii=False)
        if phase == "GRADE":
            return json.dumps(self.verdicts.pop(0), ensure_ascii=False)
        if phase == "HINT":
            return json.dumps({"text": f"看看 `add` 第 8 行 [{ref}]", "code_ref": ref, "focus_lines": [8, 9]}, ensure_ascii=False)
        if phase == "REMEDIATE":
            return json.dumps({"explanation": f"层级决定入口 [{ref}]", "fix": "不是随机无意义，而是决定入口", "takeaway": "先抽层再连边"}, ensure_ascii=False)
        return json.dumps({"answer": f"`search` 用堆取前 k 个 [{ref}]"}, ensure_ascii=False)


def _run(service: GuidedService, notebook_id: str, tutor: FakeTutor, action: str, text: str | None = None) -> dict:
    row, job = service.request(notebook_id, action, text)
    if job:
        asyncio.run(service.run_job(row.id, tutor))
    return service.view(notebook_id)["session"]


def test_guided_route_hint_ladder_remediation_and_summary(engine) -> None:
    with Session(engine) as session:
        _seed(session)
        nb = AgentRepository(session).create_conversation(title=None).id
        service = GuidedService(session)
        with pytest.raises(GuidedError):
            service.start(nb, goal="x", level="mainline")
        asyncio.run(NotebookService(session).add_repo(nb, url=REPO, loader=_loader))
        tutor = FakeTutor()

        row = service.start(nb, goal="读懂 tinyann", level="mainline")
        asyncio.run(service.run_job(row.id, tutor))
        state = service.view(nb)["session"]
        assert state["phase"] == "ready" and [s["concept"] for s in state["steps"]][:2] == ["`Index.add`", "`graph.link`"]
        assert all(s["anchors"] for s in state["steps"]) and "S9.9" not in state["steps"][1]["anchors"]

        state = _run(service, nb, tutor, "begin")
        assert state["phase"] == "checking"
        lesson = state["lesson"]
        assert lesson["points"] == [lesson["points"][0]] and "[S" in lesson["conclusion"]
        assert lesson["code"]["path"] == "tinyann/index.py" and "def add" in lesson["code"]["text"]
        assert "SECRET-ANSWER" not in json.dumps(state, ensure_ascii=False)
        with pytest.raises(GuidedError):
            service.request(nb, "next")

        tutor.verdicts = [
            {"intent": "answer", "verdict": "incorrect", "score": 0.1, "feedback": "没说到层级", "missing": ["层级=3"], "misconception": "以为是随机的"},
            {"intent": "question", "reply": "`search` 用堆 [S1.1]"},
            {"intent": "answer", "verdict": "partial", "score": 0.4, "feedback": "接近了"},
            {"intent": "answer", "verdict": "incorrect", "score": 0.0, "feedback": "还是不对"},
        ]
        state = _run(service, nb, tutor, "answer", "因为随便")
        assert state["attempts"] == 1 and state["hint_level"] == 1 and state["hints"][-1]["level"] == 1
        assert state["feedback"][-1]["missing"] == []  # "missing" can leak the answer before the reveal
        assert state["feedback"][-1]["t"] < state["hints"][-1]["t"]
        state = _run(service, nb, tutor, "answer", "search 怎么实现的？")
        assert state["asides"][-1]["question"] == "search 怎么实现的？" and state["attempts"] == 1
        state = _run(service, nb, tutor, "hint")
        assert state["hint_level"] == 2 and state["hints"][-1]["code"]["path"] == "tinyann/index.py"
        state = _run(service, nb, tutor, "answer", "跟入口有关？")
        assert state["attempts"] == 2 and state["phase"] == "checking"
        state = _run(service, nb, tutor, "answer", "不知道")
        assert state["phase"] == "revealed" and "SECRET-ANSWER" in state["remediation"]["answer"]
        assert state["check"]["reference_answer"].startswith("SECRET-ANSWER")
        assert state["feedback"][0]["missing"] == ["层级=3"]
        weak = MasteryService(session).by_key(nb)["index.add"]
        assert weak.status == "review" and weak.misconceptions

        # Step 2: correct on first try → mastered → next.
        tutor.verdicts = [{"intent": "answer", "verdict": "correct", "score": 0.95, "feedback": "对"}]
        state = _run(service, nb, tutor, "next")
        assert state["current_step"] == 1 and state["phase"] == "checking" and state["steps"][0]["status"] == "weak"
        state = _run(service, nb, tutor, "answer", "因为层级决定入口")
        assert state["phase"] == "answered" and state["steps"][1]["status"] == "mastered"
        assert MasteryService(session).by_key(nb)["graph.link"].status == "mastered"

        # Step 3: 直接告诉我 reveals; then finishing gives the summary.
        state = _run(service, nb, tutor, "next")
        state = _run(service, nb, tutor, "answer", "直接告诉我吧")
        assert state["phase"] == "revealed" and state["remediation"]["reason"] == "direct"
        assert state["remediation"]["fix"] == "" and not MasteryService(session).by_key(nb)["index.search"].misconceptions
        state = _run(service, nb, tutor, "next")
        assert state["phase"] == "done" and state["status"] == "completed"
        summary = state["summary"]
        assert [i["concept"] for i in summary["mastered"]] == ["`graph.link`"]
        assert {i["concept"] for i in summary["weak"]} == {"`Index.add`", "`Index.search`"}
        assert "引导学习" not in service.compact_state(nb)


class _RecordingTutor(FakeTutor):
    def __init__(self) -> None:
        super().__init__()
        self.prompts: list[str] = []

    async def __call__(self, recipe: str, messages: list[dict]) -> str:
        prompt = messages[-1]["content"] if messages[-1]["role"] == "user" else messages[1]["content"]
        self.prompts.append(prompt)
        return await super().__call__(recipe, messages)


def _phases(prompts: list[str]) -> list[str]:
    found = []
    for prompt in prompts:
        match = re.search(r"阶段：([A-Z]+)", prompt)
        if match:
            found.append(match.group(1))
    return found


def test_guided_session_keeps_one_lens_across_phases_and_restart(engine) -> None:
    from mo_api.models.learning_preferences import LensSnapshot
    from mo_api.models.notebook import NotebookSettingsPatch
    from mo_api.services.agent_research_facade import AgentDomainServiceFacade
    from mo_api.services.notebook_lens import render_lens_instruction
    from mo_api.storage.agent_tables import NotebookLearningSessionTable

    frozen = render_lens_instruction(LensSnapshot(lens="implementation"))
    switched = render_lens_instruction(LensSnapshot(lens="engineering"))
    balanced = render_lens_instruction(LensSnapshot())
    with Session(engine) as session:
        _seed(session)
        nb = AgentRepository(session).create_conversation(title=None).id
        asyncio.run(NotebookService(session).add_repo(nb, url=REPO, loader=_loader))
        NotebookService(session).patch_settings(
            nb, NotebookSettingsPatch(lens="implementation", expected_revision=0)
        )
        service = GuidedService(session)
        tutor = _RecordingTutor()
        row = service.start(nb, goal="读懂 tinyann 的插入", level="mainline")
        assert row.preference_snapshot == {"schema_version": 1, "lens": "implementation"}
        assert service.events(row)[-1].payload["preference_snapshot"] == row.preference_snapshot
        asyncio.run(service.run_job(row.id, tutor))
        session.refresh(row)
        assert [step["concept"] for step in row.steps] == ["`Index.add`", "`graph.link`", "`Index.search`"]
        assert row.preference_snapshot["lens"] == "implementation"
        NotebookService(session).patch_settings(
            nb, NotebookSettingsPatch(lens="engineering", expected_revision=1)
        )

        with Session(engine) as restarted:
            resumed = GuidedService(restarted)
            tutor.verdicts = [
                {"intent": "answer", "verdict": "incorrect", "score": 0.1, "feedback": "没说到层级", "missing": [], "misconception": "以为随机"},
            ]
            _run(resumed, nb, tutor, "begin")
            _run(resumed, nb, tutor, "answer", "因为随便")
            _run(resumed, nb, tutor, "reveal")
            aside = _run(resumed, nb, tutor, "answer", "顺便问一下 search 做什么")
            stored = restarted.get(NotebookLearningSessionTable, row.id)
            assert stored.preference_snapshot == {"schema_version": 1, "lens": "implementation"}
            assert stored.state.get("lesson")
            assert aside["phase"] == "revealed"
            assert [step["concept"] for step in stored.steps] == ["`Index.add`", "`graph.link`", "`Index.search`"]
            tutor.verdicts.append({"intent": "answer", "verdict": "correct", "score": 0.95, "feedback": "对"})
            second = _run(resumed, nb, tutor, "next")
            assert second["current_step"] == 1 and second["phase"] == "checking"
            answered = _run(resumed, nb, tutor, "answer", "link 连接相邻层")
            assert answered["phase"] == "answered"
            third = _run(resumed, nb, tutor, "next")
            assert third["current_step"] == 2 and third["phase"] == "checking"
            stored = restarted.get(NotebookLearningSessionTable, row.id)
            assert stored.preference_snapshot == {"schema_version": 1, "lens": "implementation"}
            assert stored.state.get("lesson")
            assert [step["concept"] for step in stored.steps] == ["`Index.add`", "`graph.link`", "`Index.search`"]
            mastered = MasteryService(restarted).record(nb, term="Index.add", status="review", source="guided")
            assert mastered.status == "review"
            abandoned, job = resumed.request(nb, "restart")
            assert job is None and abandoned.status == "abandoned"
            assert MasteryService(restarted).by_key(nb)["index.add"].status == "review"
            fresh = resumed.start(nb, goal="读懂 tinyann 的插入", level="mainline")
            assert fresh.id != row.id
            assert fresh.preference_snapshot == {"schema_version": 1, "lens": "engineering"}
            assert resumed.view(nb)["session"]["preference_snapshot"]["lens"] == "engineering"
            fresh.status = "abandoned"
            restarted.add(fresh)
            restarted.commit()

        phases = _phases(tutor.prompts)
        assert {"PLAN", "TEACH", "CHECK", "GRADE", "HINT", "REMEDIATE", "ASIDE"} <= set(phases)
        for prompt in tutor.prompts:
            if "阶段：" not in prompt:
                continue
            assert frozen in prompt and switched not in prompt
            assert "真实先修关系优先" in prompt

        session.expire_all()
        legacy = session.get(NotebookLearningSessionTable, row.id)
        legacy.preference_snapshot = {}
        legacy.status = "active"
        legacy.busy = "plan"
        legacy.phase = "planning"
        session.add(legacy)
        session.commit()
        empty = _RecordingTutor()
        asyncio.run(GuidedService(session).run_job(legacy.id, empty))
        session.refresh(legacy)
        assert legacy.preference_snapshot == {}
        assert service.view(nb)["session"]["preference_snapshot"] is None
        assert balanced in empty.prompts[0] and switched not in empty.prompts[0]

        legacy.preference_snapshot = {"schema_version": 2, "lens": "balanced"}
        legacy.busy = "plan"
        legacy.phase = "planning"
        legacy.status = "active"
        session.add(legacy)
        session.commit()
        blocked = _RecordingTutor()
        asyncio.run(GuidedService(session).run_job(legacy.id, blocked))
        session.refresh(legacy)
        assert blocked.prompts == []
        assert legacy.preference_snapshot == {"schema_version": 2, "lens": "balanced"}
        assert legacy.phase == "failed"
        assert "无法识别" in (legacy.error or "")
        assert "schema_version" not in (legacy.error or "")
        legacy.preference_snapshot = {"schema_version": 1, "lens": "implementation"}
        session.add(legacy)
        session.commit()
        retried, job = service.request(nb, "retry")
        assert retried.id == row.id and job == "teach"
        assert retried.preference_snapshot == {"schema_version": 1, "lens": "implementation"}


def test_agent_learning_plan_uses_the_same_guided_snapshot(engine, monkeypatch) -> None:
    from mo_api.models.notebook import NotebookSettingsPatch
    from mo_api.services.agent_research_facade import AgentDomainServiceFacade
    from mo_api.services.notebook_lens import render_lens_instruction
    from mo_api.models.learning_preferences import LensSnapshot
    from mo_api.storage.agent_tables import NotebookLearningSessionTable

    tutor = _RecordingTutor()

    async def complete(recipe: str, messages: list[dict]) -> str:
        return await tutor(recipe, messages)

    monkeypatch.setattr("mo_api.services.agent_research_facade._guided_complete", complete)
    with Session(engine) as session:
        _seed(session)
        nb = AgentRepository(session).create_conversation(title=None).id
        asyncio.run(NotebookService(session).add_repo(nb, url=REPO, loader=_loader))
        NotebookService(session).patch_settings(
            nb, NotebookSettingsPatch(lens="implementation", expected_revision=0)
        )
        facade = AgentDomainServiceFacade(session=session, execution_service=None)
        result = asyncio.run(facade.invoke("learning.plan", {"notebook_id": nb, "goal": "读懂 tinyann", "level": "mainline"}))
        assert result.ok
        stored = session.exec(
            select(NotebookLearningSessionTable).where(
                NotebookLearningSessionTable.conversation_id == nb,
                NotebookLearningSessionTable.status == "active",
            )
        ).first()
        assert stored.preference_snapshot["lens"] == "implementation"
        assert {"PLAN", "TEACH", "CHECK"} <= set(_phases(tutor.prompts))
        assert all(render_lens_instruction(LensSnapshot(lens="implementation")) in prompt for prompt in tutor.prompts)


def test_guided_skip_and_uncited_lesson_fails_honestly(engine) -> None:
    with Session(engine) as session:
        _seed(session)
        nb = AgentRepository(session).create_conversation(title=None).id
        asyncio.run(NotebookService(session).add_repo(nb, url=REPO, loader=_loader))
        service = GuidedService(session)
        tutor = FakeTutor()
        row = service.start(nb, goal="", level="intro")
        asyncio.run(service.run_job(row.id, tutor))
        tutor.uncited_lessons = 3  # every attempt uncited -> honest failure
        state = _run(service, nb, tutor, "begin")
        assert state["phase"] == "failed" and state["error"] and state["lesson"] is None
        state = _run(service, nb, tutor, "retry")
        assert state["phase"] == "checking"
        state = _run(service, nb, tutor, "skip")
        assert state["current_step"] == 1 and state["steps"][0]["status"] == "skipped"
        assert MasteryService(session).by_key(nb) == {}
        restarted, _job = service.request(nb, "restart")
        assert restarted.status == "abandoned" and service.view(nb)["session"] is None


def test_guided_helpers_number_code_and_link_glossary_cards(engine, monkeypatch) -> None:
    from mo_api.services.notebook_guided import _identifiers, _numbered

    chunk = "hnswalg.h · L10-12\n```cpp\nint a;\nint level = getRandomLevel(mult_);\n```"
    assert "11| int level = getRandomLevel(mult_);" in _numbered(chunk, 10)
    assert _identifiers("`getRandomLevel` / `element_levels_`")[:2] == ["getRandomLevel", "element_levels_"]

    with Session(engine) as session:
        nb = AgentRepository(session).create_conversation(title=None).id
        service = GuidedService(session)
        monkeypatch.setattr(service, "_glossary_terms", lambda _nb: ["`getRandomLevel`", "`element_levels_`", "`searchBaseLayer`", "`M_` / `maxM0_`"])
        service._record_concept(nb, "`getRandomLevel` / `element_levels_`", "review", score=0.2, misconception="以为层号固定")
        rows = MasteryService(session).by_key(nb)
        assert {"getrandomlevel / element_levels_", "getrandomlevel", "element_levels_"} <= set(rows)
        assert "searchbaselayer" not in rows and rows["getrandomlevel"].misconceptions == ["以为层号固定"]

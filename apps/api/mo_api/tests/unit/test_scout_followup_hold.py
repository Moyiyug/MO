"""The runtime's post-scout regeneration card must honour "先别改报告" in the same turn."""
from types import SimpleNamespace

import pytest

from mo_api.agents import runtime as rt


def _runtime(user_text: str):
    runtime = object.__new__(rt.AgentTurnRuntime)
    recorded: list[dict] = []
    runtime.skills = SimpleNamespace(
        get=lambda *_: SimpleNamespace(
            id="literature-scout", version="1",
            allowed_tools={"report_manage.request_regeneration@1", "research_read.scout_papers@1"},
        )
    )
    runtime.registry = SimpleNamespace(get=lambda *_: SimpleNamespace(name="report_manage.request_regeneration"))
    runtime.repository = SimpleNamespace(
        get_turn=lambda _id: SimpleNamespace(id="t1", proposed_call_count=1, conversation_id="c1"),
        record_tool_call=lambda **kw: recorded.append(kw) or SimpleNamespace(id="call2"),
    )
    runtime._turn_user_text = lambda _id: user_text
    runtime._request_approval = lambda *a, **k: "APPROVAL"
    return runtime, recorded


CALL = SimpleNamespace(
    id="call1", turn_id="t1", skill_id="literature-scout", skill_version="1",
    arguments={"task_id": "task", "focus_section": "research_landscape", "gap_query": "x"},
)
CONTENT = {"ok": True, "data": {"new_evidence_ids": ["e1", "e2"]}}


@pytest.mark.parametrize("text", ["只补证据、先别改报告", "帮我补一下第2章证据，不要重新生成报告", "只补证据，先不动报告"])
def test_held_off_rewrite_gets_no_followup_card(text):
    runtime, recorded = _runtime(text)
    assert runtime._propose_regeneration_after_scout(CALL, CONTENT) is None
    assert recorded == []


def test_plain_scout_request_still_gets_followup_card():
    runtime, recorded = _runtime("帮第2章补一轮论文证据")
    assert runtime._propose_regeneration_after_scout(CALL, CONTENT) == "APPROVAL"
    assert recorded and recorded[0]["tool_name"] == "report_manage.request_regeneration"

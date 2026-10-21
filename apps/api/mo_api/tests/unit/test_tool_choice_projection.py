"""find_tasks candidates become a pick card only when the user actually has to pick."""

from types import SimpleNamespace

from mo_api.services.conversation_service import _tool_choices


def _status(value):
    return SimpleNamespace(value=value)


def _find(seq=1):
    return SimpleNamespace(
        id="f", turn_id="t", call_seq=seq, tool_name="task_manage.find_tasks", status=_status("completed"),
        approval_id=None, error_code=None,
        result_summary={"data": {
            "candidates": [{"task_id": "a", "title": "YOLO 对比"}, {"task_id": "b", "title": "YOLO 对比"}],
            "recent_tasks": [{"task_id": "c", "title": "其它"}],
        }},
    )


class _Repo:
    def __init__(self, calls):
        self.calls = calls

    def list_tool_calls_for_turn(self, turn_id):
        return self.calls


def _later(name, seq, *, status="completed", approval_id=None, error_code=None):
    return SimpleNamespace(tool_name=name, call_seq=seq, status=_status(status), approval_id=approval_id, error_code=error_code)


def test_card_shown_when_turn_stops_to_ask():
    find = _find()
    assert [c["task_id"] for c in _tool_choices(find, _Repo([find]))] == ["a", "b"]


def test_card_hidden_when_model_answered_from_sources():
    find = _find()
    repo = _Repo([find, _later("source_read.search_sources", 2)])
    assert _tool_choices(find, repo) == []


def test_card_kept_when_pick_gate_fired_even_after_reads():
    find = _find()
    repo = _Repo([find, _later("source_read.search_sources", 2),
                  _later("report_manage.rewrite_sentence", 3, status="failed", error_code="TASK_CHOICE_REQUIRED")])
    assert len(_tool_choices(find, repo)) == 2


def test_recent_tasks_fallback_is_not_a_pick_card():
    find = _find()
    find.result_summary["data"]["candidates"] = []
    assert _tool_choices(find, _Repo([find])) == []

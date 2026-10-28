from mo_api.agents.model_protocol import _history_for_mode

MSGS = [
    {"role": "user", "content": "q"},
    {"role": "assistant", "content": "", "tool_calls": [{"id": "1"}], "reasoning_content": "kept"},
    {"role": "tool", "tool_call_id": "1", "content": "r"},
    {"role": "assistant", "content": "a"},
]


def test_thinking_keeps_saved_reasoning_and_marks_missing():
    out = _history_for_mode(MSGS, thinking=True)
    assert out[1]["reasoning_content"] == "kept"
    assert out[3]["reasoning_content"] == " "
    assert "reasoning_content" not in out[0] and "reasoning_content" not in out[2]
    assert "reasoning_content" not in MSGS[3]


def test_fast_drops_reasoning():
    assert all("reasoning_content" not in m for m in _history_for_mode(MSGS, thinking=False))

"""Unit tests for the frozen tool set, result spill, messages, and session log."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from pydantic import BaseModel

from mo_api.kernel.messages import Message, ToolCall
from mo_api.kernel.session.store import SessionStore
from mo_api.kernel.tools.registry import ToolCatalog, ToolSet
from mo_api.kernel.tools.results import spill
from mo_api.kernel.tools.schema import ToolSpec


class _Args(BaseModel):
    text: str


def _spec(name: str, description: str = "desc") -> ToolSpec:
    async def handler(ctx, args):
        return {"text": args.text}

    return ToolSpec(name, description, _Args, handler)


def test_toolset_hash_is_order_independent() -> None:
    left = ToolSet.of([_spec("b"), _spec("a", "first"), _spec("c")])
    right = ToolSet.of([_spec("c"), _spec("a", "first"), _spec("b")])

    assert left.hash == right.hash
    assert left.names() == right.names() == ["a", "b", "c"]
    assert left.provider_tools() == right.provider_tools()
    assert ToolSet.of([_spec("a", "one")]).hash != ToolSet.of([_spec("a", "two")]).hash


def test_toolset_rejects_duplicate_names() -> None:
    with pytest.raises(ValueError, match="duplicate tool names"):
        ToolSet.of([_spec("echo", "one"), _spec("echo", "two")])


def test_catalog_select_globs_and_misses() -> None:
    catalog = ToolCatalog([
        _spec("proposal.ask"),
        _spec("proposal.get"),
        _spec("research.list"),
    ])

    assert sorted(spec.name for spec in catalog.select(["proposal.*"])) == [
        "proposal.ask",
        "proposal.get",
    ]
    assert sorted(spec.name for spec in catalog.select(["*.list", "proposal.get"])) == [
        "proposal.get",
        "research.list",
    ]
    with pytest.raises(LookupError, match="tool pattern matched nothing: missing.tool"):
        catalog.select(["proposal.*", "missing.tool"])
    with pytest.raises(LookupError, match="tool pattern matched nothing: nope.\\*"):
        catalog.select(["nope.*"])


def _long_text() -> str:
    return "\n".join(f"{i:03d}|" + ("x" * 40) for i in range(100))


def test_spill_short_text_untouched(tmp_path) -> None:
    artifact_dir = tmp_path / "artifacts"
    for limit in (2, 10):
        out, path = spill("ok", limit=limit, artifact_dir=artifact_dir, call_id="c1")
        assert out == "ok"
        assert path is None
    assert not artifact_dir.exists()


def test_spill_long_text_writes_head_note_tail(tmp_path) -> None:
    text = _long_text()
    artifact_dir = tmp_path / "artifacts"
    out, path = spill(text, limit=500, artifact_dir=artifact_dir, call_id="c1")

    assert path == str(artifact_dir / "c1.txt")
    assert (artifact_dir / "c1.txt").read_text(encoding="utf-8") == text
    marker = "\n… ["
    assert marker in out
    head, _, rest = out.partition(marker)
    tail = rest.split("] …\n", 1)[1]
    assert text.startswith(head)
    assert text.endswith(tail)
    assert head and tail
    assert len(head) + len(tail) < len(text)
    assert f"{len(text)} chars, {len(text.splitlines())} lines total" in out
    assert f"full output saved to {path}" in out
    assert out.startswith("000|")
    assert "099|" in out
    assert "050|" not in out


def test_spill_without_artifact_dir_writes_no_file(monkeypatch) -> None:
    text = _long_text()
    writes: list[str] = []
    original = Path.write_text

    def _track(self, *args, **kwargs):
        writes.append(str(self))
        return original(self, *args, **kwargs)

    monkeypatch.setattr(Path, "write_text", _track)
    out, path = spill(text, limit=500, artifact_dir=None, call_id="c1")

    assert path is None
    assert writes == []
    assert "full output not saved" in out
    assert "full output saved to" not in out
    assert out.startswith("000|")
    assert "099|" in tail_of(out)
    assert "050|" not in out


def tail_of(out: str) -> str:
    return out.split("] …\n", 1)[1]


def test_message_round_trip_includes_tool_calls() -> None:
    msg = Message(
        role="assistant",
        content="hi",
        tool_calls=(ToolCall("call-1", "research_read.list_evidence", {"task_id": "任务", "limit": 2}),),
        reasoning="because",
        meta={"compaction": "c1"},
    )

    provider = msg.to_provider()
    assert provider["role"] == "assistant"
    assert provider["content"] == "hi"
    assert provider["reasoning_content"] == "because"
    assert "meta" not in provider
    call = provider["tool_calls"][0]
    assert call["id"] == "call-1"
    assert call["type"] == "function"
    assert call["function"]["name"] == "research_read.list_evidence"
    assert call["function"]["arguments"] == json.dumps(
        {"limit": 2, "task_id": "任务"}, ensure_ascii=False, sort_keys=True
    )

    restored = Message.from_json(msg.to_json())
    assert restored == msg
    assert restored.to_provider() == provider
    assert Message.from_json(restored.to_json()) == msg

    tool = Message(role="tool", content="out", tool_call_id="call-1")
    assert tool.to_provider()["tool_call_id"] == "call-1"
    assert "tool_calls" not in tool.to_provider()
    assert Message.from_json(tool.to_json()) == tool

    missing = Message.from_json({"role": "assistant"})
    assert missing.content is None
    assert missing.tool_calls == ()
    assert missing.meta == {}
    assert missing.to_provider()["content"] == ""


def test_reasoning_is_sent_only_when_tool_calls_are_present() -> None:
    thoughts = Message(role="assistant", content="answer", reasoning="chain of thought")
    sent = thoughts.to_provider()
    assert "reasoning_content" not in sent
    assert Message.from_json(thoughts.to_json()).reasoning == "chain of thought"

    with_calls = Message(
        role="assistant",
        content=None,
        tool_calls=(ToolCall("c1", "echo", {"text": "a"}),),
        reasoning="chain of thought",
    )
    assert with_calls.to_provider()["reasoning_content"] == "chain of thought"
    assert with_calls.to_provider()["content"] == ""
    assert "reasoning_content" not in with_calls.to_provider(keep_reasoning=False)
    assert Message.from_json(with_calls.to_json()).content is None

    blank = Message(
        role="assistant",
        content="x",
        tool_calls=(ToolCall("c1", "echo", {}),),
        reasoning="",
    )
    assert "reasoning_content" not in blank.to_provider()


def test_session_append_seq_increments(tmp_path) -> None:
    store = SessionStore(tmp_path)
    assert store.append("chat-1", "user", {"text": "a"}, 1.5) == 1
    assert store.append("chat-1", "assistant", {"text": "b"}, 2.5) == 2
    rows = list(store.read("chat-1"))
    assert [row["seq"] for row in rows] == [1, 2]
    assert rows[0] == {"seq": 1, "ts": 1.5, "type": "user", "payload": {"text": "a"}}
    assert rows[1]["payload"] == {"text": "b"}
    assert store.append("chat-2", "user", {"text": "z"}, 1.0) == 1
    assert SessionStore(tmp_path).append("chat-1", "tool", {"text": "c"}, 3.5) == 3


def test_session_skips_torn_last_line(tmp_path) -> None:
    store = SessionStore(tmp_path)
    store.append("ok", "user", {"n": 1}, 1.0)
    with store.path("ok").open("a", encoding="utf-8") as fh:
        fh.write('{"seq": 99, "ts": 2.0, "type": "user", "payload": {"n": 2}\n')

    fresh = SessionStore(tmp_path)
    assert list(fresh.read("ok")) == [{"seq": 1, "ts": 1.0, "type": "user", "payload": {"n": 1}}]
    assert fresh.append("ok", "assistant", {"n": 3}, 3.0) == 2
    assert [row["payload"]["n"] for row in fresh.read("ok")] == [1, 3]


@pytest.mark.parametrize(
    "session_id",
    ["", "a/b", "../etc/passwd", "has space", "x" * 129, "semi;colon", "a\\b"],
)
def test_session_rejects_unsafe_id(tmp_path, session_id: str) -> None:
    directory = tmp_path / "sessions"
    store = SessionStore(directory)
    with pytest.raises(ValueError, match="unsafe session id"):
        store.path(session_id)
    with pytest.raises(ValueError, match="unsafe session id"):
        store.append(session_id, "user", {}, 0.0)
    with pytest.raises(ValueError, match="unsafe session id"):
        list(store.read(session_id))
    assert not directory.exists()

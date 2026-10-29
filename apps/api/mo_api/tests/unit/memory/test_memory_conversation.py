import json
from types import SimpleNamespace

import pytest
from sqlmodel import SQLModel, create_engine

from mo_api.memory import conversation as mc
from mo_api.memory.service import MemoryService
from mo_api.storage import repro_memory_tables as t


@pytest.fixture
def svc(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'm.db'}")
    SQLModel.metadata.create_all(engine, tables=[t.MemoryItemTable.__table__, t.MemoryAuditTable.__table__])
    return MemoryService(engine, tmp_path / "s.json")


def M(role, content):
    return SimpleNamespace(role=role, content=content, id=content[:8])


def test_frozen_snapshot_is_byte_stable_and_respects_setting(svc, tmp_path):
    svc.remember("用户偏好中文、先给结论", kind="preference")
    a = mc.frozen_snapshot("c1", "你好", svc=svc, base=tmp_path)
    svc.remember("新加的一条记忆：研究方向是图神经网络")
    assert mc.frozen_snapshot("c1", "你好", svc=svc, base=tmp_path) == a  # frozen for c1
    assert "图神经网络" in mc.frozen_snapshot("c2", "你好", svc=svc, base=tmp_path)  # new conversation sees it
    mc.refresh_snapshot("c1", base=tmp_path)
    assert "图神经网络" in mc.frozen_snapshot("c1", "你好", svc=svc, base=tmp_path)
    svc.save_settings(retrieval=False)
    assert mc.frozen_snapshot("c3", "你好", svc=svc, base=tmp_path) == ""


async def test_extract_applies_candidates_and_respects_setting(svc):
    svc.save_settings(confirm_user_scope=False)  # auto path; confirmation covered in test_memory_gaps
    seen = []

    async def complete(msgs):
        seen.append(msgs)
        return json.dumps({"memories": [{"content": "用户的导师要求用 PyTorch 复现", "kind": "fact", "scope": "user"}]},
                          ensure_ascii=False)

    msgs = [M("user", "我导师要求必须用 PyTorch"), M("assistant", "好的"), M("tool", "x" * 50)]
    out = await mc.extract(msgs, complete, conversation_id="c1", svc=svc)
    assert [r["op"] for r in out] == ["add"]
    assert all(m["role"] != "tool" for m in seen[0][1:-1])
    out2 = await mc.extract(msgs, complete, conversation_id="c1", svc=svc)
    assert [r["op"] for r in out2] == ["noop"]
    assert "导师要求" in seen[1][-1]["content"]  # known memories are shown to the extractor
    svc.save_settings(auto_extract=False)
    assert await mc.extract(msgs, complete, conversation_id="c1", svc=svc) == []
    assert len(seen) == 2


async def test_extract_swallows_model_errors(svc):
    async def boom(msgs):
        raise RuntimeError("down")

    assert await mc.extract([M("user", "hi")], boom, conversation_id="c", svc=svc) == []


def test_should_extract_cadence():
    msgs = []
    got = []
    for i in range(7):
        msgs += [M("user", f"u{i}"), M("assistant", f"a{i}")]
        got.append(mc.should_extract(msgs))
    assert got == [True, False, False, True, False, False, True]

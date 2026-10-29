"""Plan gaps: proposals (user-scope confirmation), chip revert, conversation items, delta block."""
import pytest
from sqlmodel import SQLModel, create_engine

from mo_api.memory.conversation import DELTA_PREFIX, delta_block, extract
from mo_api.memory.service import MemoryError_, MemoryService
from mo_api.storage import repro_memory_tables


@pytest.fixture
def svc(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'm.db'}")
    SQLModel.metadata.create_all(engine, tables=[repro_memory_tables.MemoryItemTable.__table__,
                                                 repro_memory_tables.MemoryAuditTable.__table__])
    return MemoryService(engine, tmp_path / "settings.json")


def test_user_scope_candidates_are_proposed_project_scope_automatic(svc):
    rs = svc.apply_candidates([{"content": "用户只用 CPU 跑实验", "scope": "user", "kind": "fact"},
                               {"content": "项目数据集在 data/cora", "scope": "project"}],
                              scope_id="c1", source_ref="conversation:c1", confirm_user=True)
    assert [r.op for r in rs] == ["propose", "add"]
    assert [m["content"] for m in svc.list()] == ["项目数据集在 data/cora"]  # proposal not active
    assert svc.snapshot().find("CPU") == -1
    # re-proposing the same thing is a noop, also after rejection
    assert svc.propose("用户只用CPU跑实验。").op == "noop"
    svc.reject(rs[0].item["id"])
    assert svc.propose("用户只用 CPU 跑实验").op == "noop"
    with pytest.raises(MemoryError_):
        svc.confirm(rs[0].item["id"])


def test_confirm_in_place_supersedes_and_dedupes(svc):
    old = svc.remember("用户的电脑没有 GPU，只能用 CPU 跑实验").item
    p = svc.propose("用户的电脑没有 GPU，只能用 CPU 跑小规模实验").item
    r = svc.confirm(p["id"])
    assert r.op == "update" and r.item["id"] == p["id"] and r.replaced == old["id"]
    assert [m["id"] for m in svc.list()] == [p["id"]]
    dup = svc.propose("完全不同的一句：回答先给结论").item
    svc.remember("回答先给结论", kind="fact")
    assert svc.confirm(dup["id"], content="回答先给结论").op == "noop"
    with pytest.raises(MemoryError_):
        svc.propose("token = abcdefgh12345")


def test_revert_deletes_new_and_restores_superseded(svc):
    old = svc.remember("用户的电脑没有 GPU，只能用 CPU 跑实验", source_ref="conversation:c1").item
    new = svc.remember("用户的电脑没有 GPU，只能用 CPU 跑小规模实验", source_ref="conversation:c1")
    out = svc.revert(new.item["id"])
    assert out["restored"] == old["id"]
    assert [m["id"] for m in svc.list()] == [old["id"]]
    with pytest.raises(MemoryError_):
        svc.revert(new.item["id"])
    plain = svc.remember("喜欢表格", source_ref="conversation:c1").item
    assert svc.revert(plain["id"])["restored"] is None


def test_conversation_items_report_ops(svc):
    a = svc.remember("用户的电脑没有 GPU，只能用 CPU 跑实验", source_ref="conversation:c1").item
    svc.remember("用户的电脑没有 GPU，只能用 CPU 跑小规模实验", source_ref="conversation:c1")
    svc.propose("回答先给结论", source_ref="conversation:c1")
    svc.remember("别的对话", source_ref="conversation:c2")
    items = svc.conversation_items("c1")
    assert [i["op"] for i in items] == ["add", "update", "propose"]
    assert items[1]["replaced_id"] == a["id"] and items[1]["replaced_content"] == a["content"]
    assert items[0]["status"] == "superseded" and items[2]["status"] == "proposed"


async def test_extract_respects_confirm_setting(svc):
    async def complete(_):
        return '{"memories":[{"content":"用户研究 GNN","scope":"user","kind":"fact"}]}'

    msgs = [{"role": "user", "content": "我研究 GNN"}]
    r = await extract(msgs, complete, conversation_id="c1", svc=svc)
    assert r[0]["op"] == "propose"
    svc.save_settings(confirm_user_scope=False)

    async def complete2(_):
        return '{"memories":[{"content":"用户偏好先给结论再展开","scope":"user","kind":"preference"}]}'

    r = await extract(msgs, complete2, conversation_id="c1", svc=svc)
    assert r[0]["op"] == "add"


def test_delta_block_only_new_items_and_deterministic(svc):
    svc.remember("用户只用 CPU")
    snap = svc.snapshot()
    assert delta_block("c1", snap, [], svc=svc) == ""
    svc.remember("用户研究图神经网络 GNN")
    svc.remember("笔记本里的数据在 data/", scope="notebook", scope_id="other")
    d = delta_block("c1", snap, [], svc=svc)
    assert d.startswith(DELTA_PREFIX) and "GNN" in d and "data/" not in d
    assert delta_block("c1", snap, [], svc=svc) == d
    assert delta_block("c1", snap, [d], svc=svc) == ""  # announced once, never repeated
    svc.save_settings(retrieval=False)
    assert delta_block("c1", snap, [], svc=svc) == ""


def test_extractor_does_not_repropose_reverted_or_rejected(svc):
    a = svc.apply_candidates([{"content": "用户希望回答时先给结论再展开。", "scope": "user"}], confirm_user=True)[0]
    svc.confirm(a.item["id"])
    svc.revert(a.item["id"])
    b = svc.apply_candidates([{"content": "用户主要研究图神经网络（GNN）。", "scope": "user"}], confirm_user=True)[0]
    svc.reject(b.item["id"])
    p = svc.apply_candidates([{"content": "项目数据集在 data/cora", "scope": "project"}], scope_id="c1")[0]
    svc.revert(p.item["id"])
    again = svc.apply_candidates([{"content": "用户希望回答时先给结论再展开。", "scope": "user"},
                                  {"content": "用户主要研究图神经网络（GNN）。", "scope": "user"},
                                  {"content": "项目数据集在 data/cora", "scope": "project"}],
                                 scope_id="c1", confirm_user=True)
    assert again == []
    # a plain delete (memory page) is not a veto, and manual remember still works
    assert svc.remember("用户希望回答时先给结论再展开。").op in ("add", "update", "noop")

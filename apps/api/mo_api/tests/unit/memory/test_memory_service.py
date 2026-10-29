import pytest
from sqlmodel import SQLModel, create_engine

from mo_api.memory.service import MemoryError_, MemoryService, SNAPSHOT_PREFIX, parse_candidates
from mo_api.storage import repro_memory_tables  # noqa: F401


@pytest.fixture
def svc(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'm.db'}")
    SQLModel.metadata.create_all(engine, tables=[repro_memory_tables.MemoryItemTable.__table__,
                                                 repro_memory_tables.MemoryAuditTable.__table__])
    return MemoryService(engine, tmp_path / "settings.json")


def test_add_dedupe_and_supersede(svc):
    a = svc.remember("用户的电脑没有 GPU，只能用 CPU 跑实验", kind="fact")
    assert a.op == "add"
    assert svc.remember("用户的电脑没有GPU，只能用CPU跑实验。").op == "noop"
    b = svc.remember("用户的电脑没有 GPU，只能用 CPU 跑小规模实验", kind="fact")
    assert b.op == "update" and b.replaced == a.item["id"]
    active = svc.list()
    assert [m["id"] for m in active] == [b.item["id"]]
    assert {m["status"] for m in svc.list(status="all")} == {"active", "superseded"}
    assert [x["action"] for x in svc.audit(a.item["id"])] == ["create", "supersede"]


def test_secrets_refused(svc):
    for bad in ["我的 key 是 sk-abcdefghijklmnopqrstuv", "password: hunter22xx", "密钥：abcdef123456"]:
        with pytest.raises(MemoryError_) as e:
            svc.remember(bad)
        assert e.value.code == "SECRET"


def test_edit_delete_restore_audit(svc):
    m = svc.remember("回答尽量简短", kind="preference").item
    svc.edit(m["id"], content="回答尽量简短，先给结论")
    svc.delete(m["id"])
    assert svc.list() == []
    svc.restore(m["id"])
    assert svc.list()[0]["content"] == "回答尽量简短，先给结论"
    assert [x["action"] for x in svc.audit(m["id"])] == ["create", "update", "delete", "restore"]
    with pytest.raises(MemoryError_):
        svc.edit(m["id"], content="token = abcdefgh1234")


def test_search_scopes_and_snapshot_deterministic(svc):
    svc.remember("用户偏好中文回答", kind="preference")
    svc.remember("pyGAT 数据集在 data/cora", scope="project", scope_id="p1")
    svc.remember("别的项目用 CUDA 11.8", scope="project", scope_id="p2")
    hits = svc.search("cora 数据集在哪", project_id="p1")
    assert hits and hits[0]["scope_id"] == "p1"
    assert all(h["scope_id"] != "p2" for h in hits)
    snap = svc.snapshot(project_id="p1")
    assert snap.startswith(SNAPSHOT_PREFIX) and "CUDA 11.8" not in snap
    assert snap.index("偏好中文") < snap.index("data/cora")
    assert snap == svc.snapshot(project_id="p1")
    assert svc.snapshot().count("\n- ") == 1 and "data/cora" not in svc.snapshot()


def test_settings_roundtrip(svc):
    assert svc.settings() == {"retrieval": True, "auto_extract": True, "confirm_user_scope": True}
    assert svc.save_settings(retrieval=False)["retrieval"] is False
    assert svc.settings()["retrieval"] is False


def test_parse_candidates_and_apply(svc):
    text = '好的\n{"memories":[{"content":"用户研究方向是图神经网络","kind":"fact","scope":"user"},' \
           '{"content":"api_key=sk-zzzzzzzzzzzzzzzzzzzz"},{"nope":1}]}'
    cands = parse_candidates(text)
    assert len(cands) == 2
    res = svc.apply_candidates(cands, source_ref="conversation:c1")
    assert [r.op for r in res] == ["add"]
    assert parse_candidates("no json") == []

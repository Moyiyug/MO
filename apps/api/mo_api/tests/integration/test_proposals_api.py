"""开题 five-stage flow: API user actions + proposal.* agent tools through the facade."""

from __future__ import annotations

import pytest
from sqlmodel import Session

from mo_api.services.agent_research_facade import AgentDomainServiceFacade


def _nodes():
    return [
        {"id": "n1", "label": "检索增强", "prereqs": [], "cluster": "基础", "question": {"stem": "RAG 的 R 指?", "options": ["检索", "回归"], "answer_index": 0, "explain": "Retrieval"}},
        {"id": "n2", "label": "向量索引", "prereqs": ["n1"], "related": ["n1"], "cluster": "基础", "question": {"stem": "ANN 是?", "options": ["近似最近邻", "人工神经网络"], "answer_index": 0}},
        {"id": "n3", "label": "评测", "prereqs": ["n1", "n2"], "parallel": [], "cluster": "应用", "question": {"stem": "Recall@k 衡量?", "options": ["召回", "延迟"], "answer_index": 0}},
        {"id": "n4", "label": "人工标注", "prereqs": ["n1"], "parallel": ["n3"], "cluster": "应用", "question": {"stem": "金标准通常来自?", "options": ["人工标注", "随机数"], "answer_index": 0}},
    ]


@pytest.mark.asyncio
async def test_proposal_full_flow(client, engine, monkeypatch) -> None:
    created = await client.post("/api/proposals", json={"seed": "RAG 评测的可复现性", "depth": "fast"})
    assert created.status_code == 201
    cid = created.json()["conversation_id"]
    assert created.json()["stage"] == "intake"
    nb = await client.get("/api/notebooks")
    # Notebook home must not list 开题; they only appear via /api/proposals.
    assert all(i.get("kind") != "proposal" for i in nb.json()["items"])
    assert all(i["id"] != cid for i in nb.json()["items"])
    props = await client.get("/api/proposals")
    assert props.status_code == 200
    prop_items = props.json() if isinstance(props.json(), list) else props.json().get("items", [])
    assert any(p.get("conversation_id") == cid for p in prop_items)

    async def call(action, args):
        with Session(engine) as s:
            return await AgentDomainServiceFacade(session=s, execution_service=None).invoke(action, {"notebook_id": cid, **args})

    # gate: cannot advance without motivation
    r = await call("proposal.advance", {})
    assert not r.ok and r.error.code == "GATE_NOT_MET"
    assert (await call("proposal.record_intake", {"motivation": "想做 RAG 评测", "constraints": ["3 个月"], "seeds": [], "audience": ""})).ok
    r = await call("proposal.ask_frontier", {"questions": [{"question": "关注哪类任务?", "options": ["问答", "摘要"], "recommended_answer": "问答", "why": "最常见"}]})
    assert r.ok
    qid = r.data["result"]["questions"][0]["id"]
    again = await call("proposal.ask_frontier", {"questions": [{"question": "x?", "recommended_answer": "y"}]})
    assert not again.ok and again.error.code == "FRONTIER_OPEN"
    ans = await client.post(f"/api/proposals/{cid}/answers", json={"answers": [{"id": qid, "answer": "不知道"}]})
    assert ans.json()["answered"][0]["source"] == "default"
    assert any("默认" in a for a in ans.json()["contract"]["assumptions"])
    assert (await call("proposal.advance", {})).ok

    # landscape: refs must come from the scan
    async def fake_scan(service, cid_, query, *, include_repos):
        added = service.record_scan(cid_, [{"kind": "paper", "title": "RAGAS", "url": "https://arxiv.org/abs/2309.15217", "year": 2023}])
        return {"items": added, "note": None}

    monkeypatch.setattr("mo_api.services.agent_research_facade._proposal_scan", fake_scan)
    assert (await call("proposal.scan_landscape", {"query": "RAG evaluation"})).ok
    bad = await call("proposal.add_landscape_items", {"items": [{"family": "指标", "title": "X", "refs": ["P9"]}]})
    assert not bad.ok and bad.error.code == "UNKNOWN_REF"
    ok = await call("proposal.add_landscape_items", {"items": [{"family": "指标", "title": "LLM 评审指标", "refs": ["P1"]}]})
    assert ok.ok
    # Soft landscape gate: advance allowed without sidebar「感兴趣」; mentor can label too.
    assert (await call("proposal.label_landscape", {"item_id": "L1", "label": "interested"})).ok
    assert (await client.get(f"/api/proposals/{cid}")).json()["gate"]["ok"]

    # knowledge map + checkpoint (answer key hidden until answered); DAG with related/parallel
    km = await call("proposal.build_knowledge_map", {"nodes": _nodes()})
    assert km.ok and "question" not in km.data["result"]["nodes"][0]
    assert any(e["kind"] == "related" for e in km.data["result"]["edges"])
    view = (await client.get(f"/api/proposals/{cid}")).json()
    assert "answer_index" not in view["knowledge_map"]["nodes"][0]["question"]
    wrong = await client.post(f"/api/proposals/{cid}/checkpoint", json={"node_id": "n2", "choice": 1})
    res = wrong.json()["result"]
    assert res["correct"] is False and res["correct_answer"] == "近似最近邻" and res["your_answer"] == "人工神经网络"
    assert any("向量索引" in a for a in wrong.json()["contract"]["assumptions"])
    right = await client.post(f"/api/proposals/{cid}/checkpoint", json={"node_id": "n1", "choice": 0})
    assert right.json()["result"]["correct"] is True
    mastery = await client.get(f"/api/notebooks/{cid}/mastery")
    if mastery.status_code == 200:
        assert any(m.get("term") == "检索增强" for m in mastery.json())

    assert (await call("proposal.advance", {})).ok  # → converge
    assert (await call("proposal.draft_contract", {"research_question": "LLM 评审指标与人工判断一致吗?", "success_criteria": ["相关系数"]})).ok
    assert (await call("proposal.advance", {})).ok  # → vet
    dirs = await call("proposal.propose_directions", {"directions": [{"title": "指标一致性", "research_question": "Q1"}, {"title": "数据泄漏", "critiques": [
        {"kind": "feasibility", "text": "泄漏难以检测"}, {"kind": "novelty", "text": "无证据", "evidence": []}]}]})
    assert dirs.ok
    d2 = dirs.data["result"]["directions"][1]
    assert [c["kind"] for c in d2["critiques"]] == ["feasibility"]
    assert dirs.data["result"]["rejected_critiques"][0]["code"] == "CRITIQUE_WITHOUT_EVIDENCE"
    nov = await call("proposal.critique_direction", {"direction_id": "D1", "kind": "novelty", "text": "已有工作", "evidence": []})
    assert not nov.ok and nov.error.code == "CRITIQUE_WITHOUT_EVIDENCE"
    assert (await call("proposal.critique_direction", {"direction_id": "D1", "kind": "novelty", "severity": "high", "text": "RAGAS 已做", "evidence": ["P1"]})).ok
    await client.post(f"/api/proposals/{cid}/critiques/D1-c1/resolve", json={"resolution": "assumption"})
    ch = await client.post(f"/api/proposals/{cid}/directions/D1/choose")
    assert ch.json()["contract"]["research_question"] == "Q1"
    assert (await call("proposal.advance", {})).ok  # → contract
    conflict = await call("proposal.propose_tasks", {"tasks": [{"title": "t", "goal": "g", "research_mode": "paper_only", "repo_urls": ["https://github.com/a/b"]}]})
    assert not conflict.ok and conflict.error.code == "MODE_CONFLICT"
    assert (await call("proposal.propose_tasks", {"tasks": [{"title": "文献综述", "goal": "综述 LLM 评审指标与人工一致性", "research_mode": "paper_only",
        "paper_urls": ["https://arxiv.org/abs/2309.15217", "https://github.com/a/b"]}]})).ok
    assert (await client.get(f"/api/proposals/{cid}")).json()["task_proposals"][0]["paper_urls"] == ["https://arxiv.org/abs/2309.15217"]
    der = await client.post(f"/api/proposals/{cid}/derive", json={"proposal_ids": ["T1"]})
    assert der.status_code == 200, der.text
    tid = der.json()["result"][0]["task_id"]
    task = (await client.get(f"/api/tasks/{tid}")).json()
    assert task.get("research_mode") == "paper_only"
    assert (await client.post(f"/api/tasks/{tid}/plan")).status_code == 200
    # paper_only tasks have no repo gate (real derive run: approve answered 409)
    approved = await client.post(f"/api/tasks/{tid}/approve-plan", json={"disabled_step_ids": []})
    assert approved.status_code == 200, approved.text
    assert der.json()["contract"]["version"] == 1

    back = await client.post(f"/api/proposals/{cid}/back", json={"stage": "converge"})
    assert back.json()["stage"] == "converge"
    assert {s["id"]: s["state"] for s in back.json()["stages"]}["vet"] == "stale"
    lst = (await client.get("/api/proposals")).json()
    assert lst[0]["conversation_id"] == cid


@pytest.mark.asyncio
async def test_proposal_round_caps_and_depth(client, engine) -> None:
    cid = (await client.post("/api/proposals", json={"seed": "x"})).json()["conversation_id"]

    async def call(action, args):
        with Session(engine) as s:
            return await AgentDomainServiceFacade(session=s, execution_service=None).invoke(action, {"notebook_id": cid, **args})

    too_many = await call("proposal.ask_frontier", {"questions": [{"question": f"q{i}?", "recommended_answer": "a"} for i in range(6)]})
    assert not too_many.ok and too_many.error.code == "TOO_MANY_QUESTIONS"
    for _ in range(2):
        r = await call("proposal.ask_frontier", {"questions": [{"question": "q?", "recommended_answer": "a"}]})
        assert r.ok
        qid = r.data["result"]["questions"][0]["id"]
        assert (await call("proposal.record_answers", {"answers": [{"id": qid, "answer": "好"}]})).ok
    capped = await call("proposal.ask_frontier", {"questions": [{"question": "q?", "recommended_answer": "a"}]})
    assert not capped.ok and capped.error.code == "STAGE_ROUND_LIMIT"
    up = await client.post(f"/api/proposals/{cid}/depth", json={"depth": "deep"})
    assert up.json()["depth"] == "deep"
    down = await client.post(f"/api/proposals/{cid}/depth", json={"depth": "fast"})
    assert down.status_code == 409
    forced = await client.post(f"/api/proposals/{cid}/advance", json={"force": True})
    assert forced.json()["stage"] == "landscape"


@pytest.mark.asyncio
async def test_landscape_soft_gate_writes_unknowns(client, engine, monkeypatch) -> None:
    cid = (await client.post("/api/proposals", json={"seed": "soft gate", "depth": "fast"})).json()["conversation_id"]

    async def call(action, args):
        with Session(engine) as s:
            return await AgentDomainServiceFacade(session=s, execution_service=None).invoke(action, {"notebook_id": cid, **args})

    assert (await call("proposal.record_intake", {"motivation": "测软门", "constraints": [], "seeds": [], "audience": ""})).ok
    assert (await call("proposal.advance", {})).ok  # → landscape

    async def fake_scan(service, cid_, query, *, include_repos):
        return {"items": service.record_scan(cid_, [{"kind": "paper", "title": "A", "url": "https://arxiv.org/abs/1", "year": 2024}]), "note": None}

    monkeypatch.setattr("mo_api.services.agent_research_facade._proposal_scan", fake_scan)
    assert (await call("proposal.scan_landscape", {"query": "x"})).ok
    assert (await call("proposal.add_landscape_items", {"items": [{"family": "A", "title": "方法族甲", "refs": ["P1"]}]})).ok
    # No label — advance should still succeed and record unknowns
    adv = await call("proposal.advance", {})
    assert adv.ok and adv.data["result"]["stage"] == "converge"
    view = (await client.get(f"/api/proposals/{cid}")).json()
    assert any("未标注" in u for u in view["contract"]["unknowns"])

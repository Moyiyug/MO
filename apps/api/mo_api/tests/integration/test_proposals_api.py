"""开题 five-stage flow: API user actions + proposal.* agent tools through the facade."""

from __future__ import annotations

import asyncio

import pytest
from sqlmodel import Session

from mo_api.services.agent_research_facade import AgentDomainServiceFacade


@pytest.mark.asyncio
async def test_delete_proposal_archives_history_and_preserves_derived_task(client, engine):
    from mo_api.services.task_service import TaskService
    from mo_api.models.task import TaskCreateRequest

    proposal = (await client.post("/api/proposals", json={"seed": "验证归档后来源可查"})).json()
    cid = proposal["conversation_id"]
    endpoint = f"/api/proposals/{cid}"
    with Session(engine) as session:
        task = TaskService(session).create_task(TaskCreateRequest(
            goal="检查归档来源的任务", repo_urls=["https://github.com/karpathy/micrograd"],
            proposal_id=proposal["id"], research_contract={"research_question": "归档后来源可查吗？"},
        ))

    archived = await client.delete(endpoint)
    assert archived.status_code == 204, archived.text
    assert (await client.delete(endpoint)).status_code == 204
    assert cid not in {item["conversation_id"] for item in (await client.get("/api/proposals")).json()}
    assert (await client.get(endpoint)).json()["id"] == proposal["id"]
    assert (await client.get(f"/api/proposals/by-project/{proposal['id']}")).json() == {"conversation_id": cid}
    assert (await client.get(f"/api/conversations/{cid}")).json()["status"] == "archived"
    task_detail = (await client.get(f"/api/tasks/{task.task_id}")).json()
    assert task_detail["proposal_id"] == proposal["id"]
    assert task_detail["research_contract"]["research_question"] == "归档后来源可查吗？"
    read_only = await client.post(endpoint + "/depth", json={"depth": "deep"})
    assert read_only.status_code == 409
    assert read_only.json()["error"] == "PROPOSAL_ARCHIVED"


@pytest.mark.asyncio
async def test_delete_proposal_rejects_active_turn_and_non_proposal(client, engine):
    from mo_api.models.agent import TurnStatus
    from mo_api.storage.agent_repository import AgentRepository

    proposal = (await client.post("/api/proposals", json={"seed": "保留正在运行的开题"})).json()
    cid = proposal["conversation_id"]
    with Session(engine) as session:
        repo = AgentRepository(session)
        notebook = repo.create_conversation(title="普通笔记本")
        turn = repo.accept_user_message(cid, content="继续讨论", idempotency_key="pending").turn

    assert (await client.delete(f"/api/proposals/{notebook.id}")).status_code == 404
    assert (await client.get(f"/api/conversations/{notebook.id}")).json()["status"] == "idle"
    refused = await client.delete(f"/api/proposals/{cid}")
    assert refused.status_code == 409
    assert refused.json()["error"] == "PROPOSAL_BUSY"
    assert cid in {item["conversation_id"] for item in (await client.get("/api/proposals")).json()}
    with Session(engine) as session:
        AgentRepository(session).finish_turn(turn.id, status=TurnStatus.COMPLETED)
    assert (await client.delete(f"/api/proposals/{cid}")).status_code == 204


@pytest.mark.asyncio
async def test_archiving_proposal_during_discovery_prevents_stale_derivation(client, engine, monkeypatch):
    from mo_api.routers import proposals
    from mo_api.services.proposal_service import ProposalService

    cid = (await client.post("/api/proposals", json={"seed": "等待检索期间归档"})).json()["conversation_id"]
    endpoint = f"/api/proposals/{cid}"
    with Session(engine) as session:
        row = ProposalService(session).require(cid)
        row.stage = "contract"
        session.add(row)
        session.commit()

    entered = asyncio.Event()
    release = asyncio.Event()

    async def delayed_discovery(session, _cid, _ids):
        session.rollback()
        entered.set()
        await release.wait()
        return {}

    monkeypatch.setattr(proposals, "_discover_for_unseeded", delayed_discovery)
    deriving = asyncio.create_task(client.post(endpoint + "/derive", json={"proposal_ids": ["T1"]}))
    try:
        await asyncio.wait_for(entered.wait(), 3)
        assert (await client.delete(endpoint)).status_code == 204
    finally:
        release.set()
    result = await deriving
    assert result.status_code == 409, result.text
    assert result.json()["error"] == "PROPOSAL_ARCHIVED"


@pytest.mark.asyncio
async def test_uploaded_csv_scopes_resolve_by_server_mime_and_source_identity(client, engine):
    from mo_api.services.proposal_service import ProposalService

    created = await client.post("/api/proposals", json={"seed": "核对上传数据的检索范围"})
    assert created.status_code == 201, created.text
    cid = created.json()["conversation_id"]
    with Session(engine) as session:
        row = ProposalService(session).require(cid)
        row.stage = "converge"
        session.add(row)
        session.commit()

    sources_url = f"/api/notebooks/{cid}/sources"
    candidate = await client.post(sources_url + "/upload", files={
        "file": ("candidate.CSV", b"id,value\n1,7\n", "application/octet-stream"),
    })
    truth = await client.post(sources_url + "/upload", files={
        "file": ("truth.csv", b"id,value\n2,8\n", "application/octet-stream"),
    })
    notes = await client.post(sources_url + "/upload", files={
        "file": ("notes.txt", b"Some notes about retrieval.", "text/csv"),
    })
    assert candidate.status_code == truth.status_code == notes.status_code == 201
    candidate, truth, notes = candidate.json(), truth.json(), notes.json()
    assert (await client.patch(f"{sources_url}/{candidate['id']}", json={"title": "renamed.txt"})).is_success
    assert (await client.patch(f"{sources_url}/{notes['id']}", json={"title": "misleading.csv"})).is_success

    async def review(candidate_source, truth_source):
        candidate_ref, truth_ref = f"[{candidate_source['ref']}.1]", f"{truth_source['ref']}.1"
        drafted = await client.patch(f"/api/proposals/{cid}/contract", json={"experiment_design": {
            "objective": "比较同一底库的检索准确性", "evaluation_goal": "same_corpus_accuracy",
            "candidate_scope": candidate_ref, "truth_scope": truth_ref,
            "evidence_refs": {"candidate_scope": [candidate_ref], "truth_scope": [truth_ref]},
        }})
        assert drafted.status_code == 200, drafted.text
        return drafted.json()["experiment_review"]

    same = await review(candidate, candidate)
    assert same["status"] == "conditionally_consistent"
    assert {"candidate_scope", "truth_scope"} <= set(same["checked_fields"])
    different = await review(candidate, truth)
    assert different["status"] == "blocked"
    assert {issue["code"] for issue in different["issues"]} == {"TRUTH_SCOPE_MISMATCH"}
    unknown = await review(notes, notes)
    assert unknown["status"] == "needs_information"
    assert "COMPARISON_SCOPE_UNKNOWN" in {issue["code"] for issue in unknown["issues"]}
    assert candidate["mime_type"] == truth["mime_type"] == "text/csv"
    assert notes["mime_type"] == "text/plain"


@pytest.mark.asyncio
async def test_contract_experiment_review_is_server_owned_and_blocks_force(client, engine):
    from mo_api.services.proposal_service import ProposalService

    cid = (await client.post("/api/proposals", json={"seed": "留出查询后的检索实验"})).json()["conversation_id"]
    endpoint = f"/api/proposals/{cid}"
    with Session(engine) as session:
        row = ProposalService(session).require(cid)
        row.stage = "vet"
        session.add(row)
        session.commit()
    candidate = {"objective": "比较检索方法", "total_samples": 1797, "held_out_samples": 200,
                 "disjoint_query_base": True, "planned_base_sizes": [1800]}
    forged = await client.patch(endpoint + "/contract", json={"experiment_design": candidate,
        "experiment_review": {"status": "conditionally_consistent"}})
    assert forged.status_code == 422
    drafted = await client.patch(endpoint + "/contract", json={"experiment_design": candidate})
    assert drafted.status_code == 200, drafted.text
    assert drafted.json()["experiment_review"]["status"] == "blocked"
    assert not drafted.json()["gate"]["ok"]
    refused = await client.post(endpoint + "/advance", json={"force": True})
    assert refused.status_code == 409
    assert refused.json()["error"] == "EXPERIMENT_DESIGN_BLOCKED"

    source = await client.post(f"/api/notebooks/{cid}/sources", json={
        "kind": "text", "title": "实际返回数", "text": '{"experiment_conditions":{"returned_k":20}}',
    })
    assert source.is_success
    conflict = await client.patch(endpoint + "/contract", json={"experiment_design": {
        "objective": "解释 precision 和 recall", "returned_k": 10, "truth_k": 10,
        "evidence_refs": {"returned_k": [f"{source.json()['ref']}.1"]},
    }})
    assert conflict.status_code == 200, conflict.text
    assert "returned_k" in conflict.json()["experiment_review"]["unconfirmed_fields"]
    refused = await client.post(endpoint + "/advance", json={"force": True})
    assert refused.status_code == 409
    assert refused.json()["error"] == "EXPERIMENT_DESIGN_NEEDS_INFORMATION"

    with Session(engine) as session:
        facade = AgentDomainServiceFacade(session=session, execution_service=None)
        corrected = await facade.invoke("proposal.draft_contract", {"notebook_id": cid,
            "research_question": "索引策略如何影响检索方法？",
            "experiment_design": {"objective": "比较检索方法", "varied_factors": ["索引策略"],
                                  "claimed_single_factor": True}})
    assert corrected.ok
    assert (await client.get(endpoint)).json()["experiment_review"]["status"] == "conditionally_consistent"

    assert (await client.post(endpoint + "/advance", json={"force": True})).status_code == 200
    with Session(engine) as session:
        facade = AgentDomainServiceFacade(session=session, execution_service=None)
        proposed = await facade.invoke("proposal.propose_tasks", {"notebook_id": cid, "tasks": [{
            "title": "最小实验", "goal": "固定其他变量，只改变索引策略", "template": "experiment_planning",
            "paper_urls": ["https://arxiv.org/abs/2309.15217"],
        }]})
    assert proposed.ok
    derived = await client.post(endpoint + "/derive", json={"proposal_ids": ["T1"]})
    assert derived.status_code == 200, derived.text
    contract = derived.json()["contract_versions"][-1]["contract"]
    task_id = derived.json()["result"][0]["task_id"]
    task = (await client.get(f"/api/tasks/{task_id}")).json()
    assert task["research_contract"]["experiment_design"] == contract["experiment_design"]
    assert task["research_contract"]["experiment_review"] == contract["experiment_review"]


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

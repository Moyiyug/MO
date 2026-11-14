import time

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text
from sqlmodel import Session

from mo_api.repro import persistence, routes, service
from mo_api.storage.repro_memory_tables import (
    ReproArtifactTable,
    ReproCheckpointTable,
    ReproProjectTable,
    ReproRequestTable,
    ReproRunTable,
    ReproStepTable,
)


@pytest.mark.asyncio
async def test_delete_history_checks_other_attempts_and_preserves_workspace(tmp_path, engine, monkeypatch):
    workspace = tmp_path / "repro-example"
    workspace.mkdir()
    (workspace / "report.md").write_text("existing artifact", encoding="utf-8")
    monkeypatch.setattr(persistence.db, "get_engine", lambda: engine)
    svc = service.ReproService()
    stale_service = service.ReproService()
    stale_service.runs["finished"] = service.ReproRun(
        "finished", "example", "Project", "", None, "", workspace, status="done", _legacy_persisted=True,
    )
    monkeypatch.setattr(routes, "get_repro_service", lambda: svc)
    with Session(engine) as session:
        session.add(ReproProjectTable(id="example", title="Project", repo_url="", notebook_id="linked",
                                     workspace_path=str(workspace)))
        session.add(ReproProjectTable(id="other", title="Unrelated", repo_url="", workspace_path=str(workspace)))
        session.flush()
        session.add_all([
            ReproRunTable(id="finished", project_id="example", status="done"),
            ReproRunTable(id="candidate", project_id="example", attempt=2, status="approved"),
            ReproRunTable(id="unrelated", project_id="other", status="done"),
        ])
        session.flush()
        session.add_all([
            ReproStepTable(id="step", run_id="finished", seq=1, stage="report"),
            ReproArtifactTable(id="artifact", run_id="finished", kind="report", path="report.md"),
            ReproCheckpointTable(run_id="candidate", owner="worker", heartbeat=time.time(), snapshot={}),
            ReproRequestTable(source_run_id="finished", request_id="request", input_hash="hash",
                             receipt={"run_id": "candidate"}),
        ])
        session.commit()

    app = FastAPI()
    app.include_router(routes.router)
    endpoint = "/repro/runs/finished"
    async with AsyncClient(transport=ASGITransport(app=app, client=("127.0.0.1", 1234)),
                           base_url="http://test") as client:
        blocked = await client.delete(endpoint)
        assert blocked.status_code == 409 and blocked.json()["error"] == "RUN_BUSY"
        with Session(engine) as session:
            checkpoint = session.get(ReproCheckpointTable, "candidate")
            checkpoint.heartbeat = time.time() - persistence.LEASE_SECONDS - 1
            session.commit()

        deleted = await client.delete(endpoint)
        assert deleted.status_code == 200
        assert set(deleted.json()["deleted_run_ids"]) == {"finished", "candidate"}
        assert (await client.get(endpoint)).status_code == 404
        assert (await client.get("/repro/runs/candidate")).status_code == 404
        assert (await client.delete(endpoint)).status_code == 404
        assert (await client.get("/repro/runs/unrelated")).status_code == 200

    with pytest.raises(service.ReproError, match="没有这个复现运行"):
        stale_service.get("finished")
    assert [run["id"] for run in stale_service.list()] == ["unrelated"]

    with Session(engine) as session:
        assert session.get(ReproProjectTable, "example") is None
        assert session.get(ReproStepTable, "step") is None
        assert session.get(ReproArtifactTable, "artifact") is None
        assert session.get(ReproCheckpointTable, "candidate") is None
        assert session.get(ReproRequestTable, ("finished", "request")) is None
        assert session.execute(text("PRAGMA foreign_key_check")).all() == []
    assert (workspace / "report.md").read_text(encoding="utf-8") == "existing artifact"

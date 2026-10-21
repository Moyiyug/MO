"""Async notebook routes and guided jobs must not hold a pooled DB connection across slow awaits.

The pool here has 2 connections and a 2 s checkout timeout. A request that sits on its connection
while awaiting would make the third concurrent request block the event loop in a sync checkout
and fail with a pool timeout; with the fix every request and job completes.
"""

from __future__ import annotations

import asyncio

import httpx
from sqlalchemy.pool import QueuePool
from sqlmodel import Session, SQLModel, create_engine, select

from mo_api.services import notebook_guided
from mo_api.services.notebook_ingest import ParsedSource
from mo_api.services.notebook_service import NotebookService
from mo_api.services.session_release import release_idle, track_flushes
from mo_api.storage.agent_repository import AgentRepository
from mo_api.storage.agent_tables import NotebookLearningSessionTable
from mo_api.tests.unit.test_notebook_guided import FakeTutor
from mo_api.tests.unit.test_notebook_repo_studio import REPO, _loader, _seed


def _small_engine(tmp_path):
    eng = create_engine(
        f"sqlite:///{tmp_path / 'pool.db'}", connect_args={"check_same_thread": False},
        poolclass=QueuePool, pool_size=1, max_overflow=1, pool_timeout=2,
    )
    SQLModel.metadata.create_all(eng)
    return eng


def _app(eng):
    from mo_api.main import app
    from mo_api.storage.db import get_session

    def session_dep():
        with Session(eng) as session:
            yield session

    app.dependency_overrides[get_session] = session_dep
    return app, get_session


def test_release_idle_only_ends_read_only_transactions(tmp_path) -> None:
    eng = _small_engine(tmp_path)
    with Session(eng) as session:
        _seed(session)
    with Session(eng) as session:
        track_flushes(session)
        session.exec(select(NotebookLearningSessionTable)).all()
        assert session.in_transaction() and release_idle(session) and not session.in_transaction()
        conv = AgentRepository(session).create_conversation(title=None)  # commits
        session.add(NotebookLearningSessionTable(id="g1", conversation_id=conv.id, goal="x", level="mainline"))
        assert not release_idle(session) and session.in_transaction()  # pending insert kept
        session.flush()
        assert not release_idle(session)  # flushed but uncommitted: still not committed early
        session.rollback()
        assert session.get(NotebookLearningSessionTable, "g1") is None
    eng.dispose()


def test_parallel_url_sources_do_not_exhaust_the_pool(tmp_path, monkeypatch) -> None:
    eng = _small_engine(tmp_path)
    with Session(eng) as session:
        _seed(session)
        nb = AgentRepository(session).create_conversation(title=None).id

    async def slow_fetch(url: str) -> ParsedSource:
        await asyncio.sleep(0.3)  # a slow web page
        return ParsedSource(title=url, text="正文 " * 200, mime_type="text/html", final_url=url)

    monkeypatch.setattr("mo_api.routers.notebooks.fetch_url", slow_fetch)
    app, dep = _app(eng)

    async def main():
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://t") as client:
            posts = [client.post(f"/api/notebooks/{nb}/sources", json={"kind": "url", "url": f"https://example.com/{i}"}) for i in range(8)]
            return await asyncio.wait_for(asyncio.gather(*posts), timeout=30)

    try:
        codes = [r.status_code for r in asyncio.run(main())]
    finally:
        app.dependency_overrides.pop(dep, None)
    assert codes == [201] * 8
    with Session(eng) as session:
        assert len(NotebookService(session).list_sources(nb)) == 8
    eng.dispose()


def test_parallel_guided_starts_finish_on_a_tiny_pool(tmp_path, monkeypatch) -> None:
    eng = _small_engine(tmp_path)
    with Session(eng) as session:
        _seed(session)
        nbs = []
        for _ in range(6):
            nb = AgentRepository(session).create_conversation(title=None).id
            asyncio.run(NotebookService(session).add_repo(nb, url=REPO, loader=_loader))
            nbs.append(nb)
    tutor = FakeTutor()

    class Gateway:
        async def complete_recipe(self, recipe, messages, **_kw):
            await asyncio.sleep(0.2)  # the tutor model thinking
            return await tutor(recipe, messages)

    import mo_api.adapters.model_gateway.gateway as gw_mod
    import mo_api.storage.db as db_mod

    monkeypatch.setattr(gw_mod, "get_model_gateway", lambda: Gateway())
    monkeypatch.setattr(db_mod, "get_engine", lambda: eng)
    monkeypatch.setenv("MO_GUIDED_CONCURRENCY", "3")
    app, dep = _app(eng)

    async def main():
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://t") as client:
            posts = [client.post(f"/api/notebooks/{nb}/guided/start", json={"goal": "读懂 tinyann", "level": "mainline"}) for nb in nbs]
            res = await asyncio.wait_for(asyncio.gather(*posts), timeout=30)
            await asyncio.wait_for(asyncio.gather(*list(notebook_guided._BACKGROUND)), timeout=30)
            return res

    try:
        codes = [r.status_code for r in asyncio.run(main())]
    finally:
        app.dependency_overrides.pop(dep, None)
    assert codes == [202] * 6
    with Session(eng) as session:
        rows = session.exec(select(NotebookLearningSessionTable)).all()
        assert len(rows) == 6 and all(r.phase == "ready" and not r.busy for r in rows), [(r.phase, r.busy, r.error) for r in rows]
    eng.dispose()

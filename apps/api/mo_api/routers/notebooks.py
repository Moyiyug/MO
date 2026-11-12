"""Notebook API: notebooks, sources (task/repo/url/text/file + repo tree), notes, Studio, settings, guide.

A notebook id is an Agent conversation id. Create = POST /api/conversations;
delete = DELETE /api/conversations/{id} (archive). PRD F-016/F-017 extension.
"""

from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, File, Query, Response, UploadFile, status
from fastapi.responses import JSONResponse
from sqlmodel import Session

from ..models.notebook import (
    ConceptMastery,
    GuidedAction,
    GuidedStart,
    ConceptMasteryReset,
    ConceptMasteryUpdate,
    NotebookNote,
    NotebookNoteCreate,
    NotebookNoteUpdate,
    NotebookPage,
    NotebookRename,
    NotebookSource,
    NotebookSourceCreate,
    NotebookSourceDetail,
    NotebookSourceFile,
    NotebookSourceUpdate,
    NotebookGuide,
    NotebookSettingsPatch,
    NotebookSettingsPut,
    NotebookSettingsResponse,
    RepoOption,
    RepoTree,
    RepoTreeUpdate,
    StudioRequest,
    TaskOption,
)
from ..services.notebook_ingest import MAX_UPLOAD_BYTES, SourceIngestError, fetch_url, parse_upload
from ..services.notebook_mastery import MasteryService
from ..services.learning_preferences import NotebookArchivedError, SettingsConflictError
from ..services.notebook_service import NotebookService
from ..services import notebook_guided, notebook_studio
from ..services.session_release import release_idle
from ..storage.agent_repository import AgentRecordNotFound
from ..storage.db import get_session

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/notebooks", tags=["notebooks"])


def _not_found() -> JSONResponse:
    return JSONResponse(status_code=404, content={"error": "NOT_FOUND", "detail": "笔记本或条目不存在。"})


def _ingest_error(exc: SourceIngestError) -> JSONResponse:
    return JSONResponse(status_code=422, content={"error": exc.code, "detail": exc.message})


def _settings_error(exc: SettingsConflictError | NotebookArchivedError) -> JSONResponse:
    return JSONResponse(status_code=exc.status_code, content={"error": exc.code, "detail": exc.detail})


@router.get("", response_model=NotebookPage)
def list_notebooks(
    limit: int = Query(default=60, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    q: str | None = Query(default=None, max_length=200),
    session: Session = Depends(get_session),
) -> NotebookPage:
    return NotebookService(session).list_notebooks(limit=limit, offset=offset, query=q)


@router.get("/repo-options", response_model=list[RepoOption])
def repo_options(
    q: str | None = Query(default=None, max_length=200),
    limit: int = Query(default=30, ge=1, le=100),
    session: Session = Depends(get_session),
) -> list[RepoOption]:
    return NotebookService(session).repo_options(q, limit=limit)


@router.get("/task-options", response_model=list[TaskOption])
def task_options(
    q: str | None = Query(default=None, max_length=200),
    limit: int = Query(default=30, ge=1, le=100),
    session: Session = Depends(get_session),
) -> list[TaskOption]:
    return NotebookService(session).task_options(q, limit=limit)


@router.patch("/{notebook_id}", status_code=status.HTTP_204_NO_CONTENT)
def rename_notebook(notebook_id: str, payload: NotebookRename, session: Session = Depends(get_session)):
    try:
        NotebookService(session).rename(notebook_id, payload.title)
    except AgentRecordNotFound:
        return _not_found()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/{notebook_id}/sources", response_model=list[NotebookSource])
def list_sources(notebook_id: str, session: Session = Depends(get_session)):
    try:
        return NotebookService(session).list_sources(notebook_id)
    except AgentRecordNotFound:
        return _not_found()


@router.get("/{notebook_id}/deleted-sources")
def list_deleted_sources(notebook_id: str, session: Session = Depends(get_session)):
    """Tombstones of deleted sources: old [S#.#] citations show 「来源已删除」 (P1-2)."""
    try:
        return NotebookService(session).deleted_sources(notebook_id)
    except AgentRecordNotFound:
        return _not_found()


@router.post("/{notebook_id}/sources", response_model=NotebookSource, status_code=201)
async def add_source(notebook_id: str, payload: NotebookSourceCreate, session: Session = Depends(get_session)):
    service = NotebookService(session)
    try:
        service.list_sources(notebook_id)
        release_idle(session)  # the fetch below can take seconds; don't hold a pooled connection
        if payload.kind == "task":
            if not payload.task_id:
                raise SourceIngestError("TASK_REQUIRED", "请选择一个研究任务。")
            return service.add_task(notebook_id, payload.task_id)
        if payload.kind == "repo":
            return await service.add_repo(notebook_id, url=payload.url, task_id=payload.task_id)
        if payload.kind == "paper":
            if not payload.url:
                raise SourceIngestError("PAPER_URL_INVALID", "请输入 arXiv 编号、DOI 或论文链接。")
            return await service.add_paper(notebook_id, payload.url)
        if payload.kind == "url":
            if not payload.url:
                raise SourceIngestError("URL_INVALID", "请输入网址。")
            parsed = await fetch_url(payload.url)
            if payload.title:
                parsed = parsed.__class__(
                    title=payload.title, text=parsed.text, mime_type=parsed.mime_type, final_url=parsed.final_url
                )
            return service.add_parsed(notebook_id, parsed, kind="url", url=payload.url)
        if not payload.text:
            raise SourceIngestError("TEXT_EMPTY", "文本内容为空。")
        return service.add_text(notebook_id, title=payload.title, text=payload.text)
    except AgentRecordNotFound:
        return _not_found()
    except SourceIngestError as exc:
        return _ingest_error(exc)
    finally:
        session.close()


@router.post("/{notebook_id}/sources/upload", response_model=NotebookSource, status_code=201)
async def upload_source(notebook_id: str, file: UploadFile = File(...), session: Session = Depends(get_session)):
    service = NotebookService(session)
    try:
        service.list_sources(notebook_id)
        release_idle(session)
        data = await file.read(MAX_UPLOAD_BYTES + 1)
        parsed = parse_upload(file.filename or "上传文件", data)
        return service.add_parsed(notebook_id, parsed, kind="file")
    except AgentRecordNotFound:
        return _not_found()
    except SourceIngestError as exc:
        return _ingest_error(exc)
    finally:
        session.close()


@router.get("/{notebook_id}/sources/{source_id}", response_model=NotebookSourceDetail)
def get_source(notebook_id: str, source_id: str, session: Session = Depends(get_session)):
    try:
        return NotebookService(session).get_source(notebook_id, source_id)
    except AgentRecordNotFound:
        return _not_found()


@router.get("/{notebook_id}/sources/{source_id}/tree", response_model=RepoTree)
def get_repo_tree(notebook_id: str, source_id: str, session: Session = Depends(get_session)):
    try:
        return NotebookService(session).repo_tree(notebook_id, source_id)
    except AgentRecordNotFound:
        return _not_found()


@router.put("/{notebook_id}/sources/{source_id}/tree", response_model=RepoTree)
def put_repo_tree(notebook_id: str, source_id: str, payload: RepoTreeUpdate, session: Session = Depends(get_session)):
    try:
        return NotebookService(session).set_repo_tree(notebook_id, source_id, payload.disabled_nodes)
    except AgentRecordNotFound:
        return _not_found()


@router.get("/{notebook_id}/sources/{source_id}/file", response_model=NotebookSourceFile)
def get_source_file(
    notebook_id: str,
    source_id: str,
    path: str = Query(min_length=1, max_length=600),
    session: Session = Depends(get_session),
):
    try:
        return NotebookService(session).source_file(notebook_id, source_id, path)
    except AgentRecordNotFound:
        return _not_found()


@router.get("/{notebook_id}/settings", response_model=NotebookSettingsResponse)
def get_settings(notebook_id: str, session: Session = Depends(get_session)):
    try:
        return NotebookService(session).read_settings(notebook_id)
    except AgentRecordNotFound:
        return _not_found()


@router.patch("/{notebook_id}/settings", response_model=NotebookSettingsResponse)
def patch_settings(notebook_id: str, payload: NotebookSettingsPatch, session: Session = Depends(get_session)):
    try:
        return NotebookService(session).patch_settings(notebook_id, payload)
    except AgentRecordNotFound:
        return _not_found()
    except (SettingsConflictError, NotebookArchivedError) as exc:
        return _settings_error(exc)


@router.put("/{notebook_id}/settings", response_model=NotebookSettingsResponse)
def put_settings(notebook_id: str, payload: NotebookSettingsPut, session: Session = Depends(get_session)):
    try:
        return NotebookService(session).put_settings(notebook_id, payload)
    except AgentRecordNotFound:
        return _not_found()
    except (SettingsConflictError, NotebookArchivedError) as exc:
        return _settings_error(exc)


@router.get("/{notebook_id}/guide", response_model=NotebookGuide)
def get_guide(notebook_id: str, session: Session = Depends(get_session)):
    try:
        return NotebookService(session).guide(notebook_id)
    except AgentRecordNotFound:
        return _not_found()


@router.post("/{notebook_id}/studio", response_model=NotebookNote, status_code=202)
async def start_studio(notebook_id: str, payload: StudioRequest, session: Session = Depends(get_session)):
    try:
        note = notebook_studio.StudioService(session).start(notebook_id, payload.kind, payload.focus, intent=payload.intent)
    except AgentRecordNotFound:
        return _not_found()
    except SourceIngestError as exc:
        return _ingest_error(exc)
    finally:
        # This route is async, so its sync session lives on the event loop: give the pooled
        # connection back now rather than after the response is sent. With ~16 Studio clicks at
        # once the waiting requests used to exhaust the pool and block the loop for everyone.
        session.close()
    notebook_studio.launch(note.id)
    return note


@router.patch("/{notebook_id}/sources/{source_id}", response_model=NotebookSource)
def update_source(notebook_id: str, source_id: str, payload: NotebookSourceUpdate, session: Session = Depends(get_session)):
    try:
        return NotebookService(session).update_source(
            notebook_id, source_id, enabled=payload.enabled, title=payload.title
        )
    except AgentRecordNotFound:
        return _not_found()


@router.delete("/{notebook_id}/sources/{source_id}", status_code=204)
def delete_source(notebook_id: str, source_id: str, session: Session = Depends(get_session)):
    try:
        NotebookService(session).delete_source(notebook_id, source_id)
    except AgentRecordNotFound:
        return _not_found()
    return Response(status_code=204)


@router.get("/{notebook_id}/notes", response_model=list[NotebookNote])
def list_notes(notebook_id: str, session: Session = Depends(get_session)):
    try:
        notebook_studio.recover_stale(session)
        return NotebookService(session).list_notes(notebook_id)
    except AgentRecordNotFound:
        return _not_found()


@router.get("/{notebook_id}/notes/{note_id}/callgraph")
def note_callgraph(notebook_id: str, note_id: str, session: Session = Depends(get_session)):
    """Structured call-path graph of a 调用路径导览 note.

    New notes carry ``meta.callgraph`` (validated at generation). Older notes get a chain built
    from their steps/Markdown on the fly, validated against the currently checked sources.
    """
    from ..services import notebook_callgraph

    service = NotebookService(session)
    try:
        note = next((n for n in service.list_notes(notebook_id) if n.id == note_id), None)
    except AgentRecordNotFound:
        return _not_found()
    if note is None or note.kind != "call_paths":
        return _not_found()
    stored = (note.meta or {}).get("callgraph")
    if isinstance(stored, dict) and stored.get("paths"):
        return stored
    if note.status != "ready":
        return JSONResponse(status_code=409, content={"error": "NOT_READY", "detail": "调用路径还在生成中。"})
    chunks = notebook_callgraph.chunk_infos(service.enabled_chunks(notebook_id))
    graph = notebook_callgraph.fallback_graph(note.content, note.meta, chunks)
    if graph is None:
        return JSONResponse(status_code=404, content={"error": "NO_GRAPH", "detail": "这份笔记里没有可识别的调用步骤。"})
    return graph


@router.post("/{notebook_id}/notes", response_model=NotebookNote, status_code=201)
def create_note(notebook_id: str, payload: NotebookNoteCreate, session: Session = Depends(get_session)):
    try:
        return NotebookService(session).create_note(
            notebook_id,
            title=payload.title,
            content=payload.content,
            source_message_id=payload.source_message_id,
            origin=payload.origin,
        )
    except AgentRecordNotFound:
        return _not_found()
    except SourceIngestError as exc:
        return _ingest_error(exc)


@router.patch("/{notebook_id}/notes/{note_id}", response_model=NotebookNote)
def update_note(notebook_id: str, note_id: str, payload: NotebookNoteUpdate, session: Session = Depends(get_session)):
    try:
        return NotebookService(session).update_note(
            notebook_id, note_id, title=payload.title, content=payload.content, progress=payload.progress
        )
    except AgentRecordNotFound:
        return _not_found()


@router.delete("/{notebook_id}/notes/{note_id}", status_code=204)
def delete_note(notebook_id: str, note_id: str, session: Session = Depends(get_session)):
    try:
        NotebookService(session).delete_note(notebook_id, note_id)
    except AgentRecordNotFound:
        return _not_found()
    return Response(status_code=204)


def _guided_error(exc: "notebook_guided.GuidedError") -> JSONResponse:
    status_code = 409 if exc.code in {"BUSY", "BAD_PHASE"} else 422
    return JSONResponse(status_code=status_code, content={"error": exc.code, "detail": exc.message})


@router.get("/{notebook_id}/guided")
def guided_state(notebook_id: str, session: Session = Depends(get_session)):
    """Guided learning state (route, current lesson/check, hints, feedback); hidden answers stay hidden."""
    try:
        notebook_guided.recover_stale(session)
        return notebook_guided.GuidedService(session).view(notebook_id)
    except AgentRecordNotFound:
        return _not_found()


@router.post("/{notebook_id}/guided/start", status_code=202)
async def guided_start(notebook_id: str, payload: GuidedStart, session: Session = Depends(get_session)):
    try:
        service = notebook_guided.GuidedService(session)
        row = service.start(notebook_id, goal=payload.goal, level=payload.level)
        notebook_guided.launch(row.id)
        return service.view(notebook_id)
    except AgentRecordNotFound:
        return _not_found()
    except notebook_guided.GuidedError as exc:
        return _guided_error(exc)
    finally:
        # async route: hand the pooled connection back now, not after the response is sent
        session.close()


@router.post("/{notebook_id}/guided/action", status_code=202)
async def guided_action(notebook_id: str, payload: GuidedAction, session: Session = Depends(get_session)):
    try:
        service = notebook_guided.GuidedService(session)
        row, job = service.request(notebook_id, payload.action, payload.text)
        if job:
            notebook_guided.launch(row.id)
        return service.view(notebook_id)
    except AgentRecordNotFound:
        return _not_found()
    except notebook_guided.GuidedError as exc:
        return _guided_error(exc)
    finally:
        # async route: hand the pooled connection back now, not after the response is sent
        session.close()


@router.get("/{notebook_id}/mastery", response_model=list[ConceptMastery])
def list_mastery(notebook_id: str, session: Session = Depends(get_session)):
    """Per-concept mastery shared by flashcards, quiz and guided learning."""
    try:
        return MasteryService(session).list(notebook_id)
    except AgentRecordNotFound:
        return _not_found()


@router.put("/{notebook_id}/mastery", response_model=ConceptMastery)
def record_mastery(notebook_id: str, payload: ConceptMasteryUpdate, session: Session = Depends(get_session)):
    try:
        return MasteryService(session).record(
            notebook_id, term=payload.term, status=payload.status, source=payload.source, note_id=payload.note_id
        )
    except AgentRecordNotFound:
        return _not_found()
    except ValueError:
        return JSONResponse(status_code=422, content={"error": "EMPTY_CONCEPT", "detail": "术语不能为空。"})


@router.post("/{notebook_id}/mastery/reset")
def reset_mastery(notebook_id: str, payload: ConceptMasteryReset, session: Session = Depends(get_session)):
    try:
        return {"reset": MasteryService(session).reset(notebook_id, payload.terms)}
    except AgentRecordNotFound:
        return _not_found()


@router.post("/{notebook_id}/notes/{note_id}/to-source", response_model=NotebookSource, status_code=201)
def note_to_source(notebook_id: str, note_id: str, session: Session = Depends(get_session)):
    try:
        return NotebookService(session).note_to_source(notebook_id, note_id)
    except AgentRecordNotFound:
        return _not_found()
    except SourceIngestError as exc:
        return _ingest_error(exc)


@router.post("/{notebook_id}/notes/export")
def export_notes(notebook_id: str, format: str = Query(default="md"), session: Session = Depends(get_session)):
    service = NotebookService(session)
    try:
        notes = service.list_notes(notebook_id)
        title = next(
            (item.title for item in service.list_notebooks(limit=200).items if item.id == notebook_id),
            "笔记本",
        )
    except AgentRecordNotFound:
        return _not_found()
    markdown = "\n\n".join(f"## {note.title}\n\n{note.content}" for note in reversed(notes)) or "（暂无笔记）"
    appendix = service.citation_appendix(notebook_id, markdown)
    if appendix:
        markdown = f"{markdown}\n\n{appendix}"
    if format == "docx":
        from ..services.docx_writer import markdown_to_docx

        return Response(
            content=markdown_to_docx(markdown, title=title),
            media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            headers={"Content-Disposition": 'attachment; filename="mo-notebook-notes.docx"'},
        )
    return Response(
        content=f"# {title}\n\n{markdown}\n",
        media_type="text/markdown; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="mo-notebook-notes.md"'},
    )


@router.post("/{notebook_id}/notes/{note_id}/export")
def export_note(notebook_id: str, note_id: str, format: str = Query(default="md"), session: Session = Depends(get_session)):
    try:
        note = next((n for n in NotebookService(session).list_notes(notebook_id) if n.id == note_id), None)
    except AgentRecordNotFound:
        return _not_found()
    if note is None:
        return _not_found()
    appendix = NotebookService(session).citation_appendix(notebook_id, note.content)
    if appendix:
        note = note.model_copy(update={"content": f"{note.content}\n\n{appendix}"})
    if format == "docx":
        from ..services.docx_writer import markdown_to_docx

        return Response(
            content=markdown_to_docx(note.content, title=note.title),
            media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            headers={"Content-Disposition": 'attachment; filename="mo-note.docx"'},
        )
    return Response(
        content=f"# {note.title}\n\n{note.content}\n",
        media_type="text/markdown; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="mo-note.md"'},
    )


# ---- discover sources dialog (PLAN §4) -------------------------------------------------------
from pydantic import BaseModel, Field as _Field  # noqa: E402

from ..services import notebook_discover  # noqa: E402


class DiscoverRequest(BaseModel):
    goal: str = _Field(min_length=2, max_length=300)
    kinds: list[str] = _Field(default_factory=lambda: ["repo", "paper"])


class BatchItem(BaseModel):
    kind: str
    ref: str = _Field(min_length=1, max_length=500)


class BatchRequest(BaseModel):
    items: list[BatchItem] = _Field(min_length=1, max_length=10)


@router.post("/{notebook_id}/discover", status_code=202)
async def start_discover(notebook_id: str, payload: DiscoverRequest, session: Session = Depends(get_session)):
    kinds = [k for k in payload.kinds if k in {"repo", "paper"}] or ["repo", "paper"]
    try:
        row = notebook_discover.DiscoverService(session).start(notebook_id, payload.goal, kinds)
        out = notebook_discover.public(row)
    except AgentRecordNotFound:
        return _not_found()
    finally:
        session.close()
    notebook_discover.launch(out["id"])
    return out


@router.get("/{notebook_id}/discover/latest")
def latest_discover(notebook_id: str, session: Session = Depends(get_session)):
    return notebook_discover.public(notebook_discover.DiscoverService(session).get(notebook_id), session)


@router.get("/{notebook_id}/discover/{run_id}")
def get_discover(notebook_id: str, run_id: str, session: Session = Depends(get_session)):
    row = notebook_discover.DiscoverService(session).get(notebook_id, run_id)
    return notebook_discover.public(row, session) if row else _not_found()


@router.post("/{notebook_id}/sources/batch")
async def batch_add_sources(notebook_id: str, payload: BatchRequest, session: Session = Depends(get_session)):
    """Add the sources picked in the discover dialog; each item reports its own outcome."""
    service = NotebookService(session)
    try:
        service.list_sources(notebook_id)
    except AgentRecordNotFound:
        session.close()
        return _not_found()
    results = []
    try:
        for item in payload.items:
            try:
                if item.kind == "repo":
                    source = await service.add_repo(notebook_id, url=item.ref, task_id=None)
                elif item.kind == "paper":
                    source = await service.add_paper(notebook_id, item.ref)
                else:
                    raise SourceIngestError("KIND_INVALID", "不支持的来源类型。")
                results.append({"ref": item.ref, "ok": True, "source": source.model_dump(mode="json")})
            except SourceIngestError as exc:
                logger.warning("NOTEBOOK_BATCH_ADD_FAILED notebook=%s kind=%s ref=%s code=%s", notebook_id, item.kind, item.ref[:200], exc.code)
                results.append({"ref": item.ref, "ok": False, "error": exc.code, "detail": exc.message})
            except Exception as exc:  # noqa: BLE001 - one bad item must not fail the batch
                logger.exception("NOTEBOOK_BATCH_ADD_FAILED notebook=%s kind=%s ref=%s code=ADD_FAILED", notebook_id, item.kind, item.ref[:200])
                results.append({"ref": item.ref, "ok": False, "error": "ADD_FAILED", "detail": type(exc).__name__})
    finally:
        session.close()
    return {"results": results, "added": sum(1 for r in results if r["ok"])}

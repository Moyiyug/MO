"""Lens preference defaults, field PATCH, and revision CAS.

These tests call the shipped settings services and the database. A passing
run means a missing row is not inserted, a stale revision loses, and a
matching save does not write.
"""

from __future__ import annotations

import re
import threading
import urllib.request

import pytest
from pydantic import ValidationError
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session

from mo_api.models.learning_preferences import LensSnapshot, LearningPreferencesPatch
from mo_api.models.notebook import NotebookSettings, NotebookSettingsPatch, NotebookSettingsPut
from mo_api.services.notebook_lens import render_lens_instruction
from mo_api.services.learning_preferences import (
    LearningPreferencesService,
    NotebookArchivedError,
    SettingsConflictError,
    commit_session,
    is_unique_violation,
)
from mo_api.services.notebook_service import NotebookService
from mo_api.storage.agent_repository import AgentRecordNotFound, AgentRepository
from mo_api.storage.agent_tables import LearningPreferencesTable, NotebookSettingsTable


def _notebook(engine) -> str:
    with Session(engine) as session:
        return AgentRepository(session).create_conversation(title="lens").id


def _counts(engine) -> tuple[int, int]:
    with engine.connect() as connection:
        settings = connection.execute(text("SELECT COUNT(*) FROM notebook_settings")).scalar_one()
        preferences = connection.execute(text("SELECT COUNT(*) FROM learning_preferences")).scalar_one()
    return int(settings), int(preferences)


def _settings_stamp(engine, notebook_id: str) -> tuple[object, object] | None:
    with engine.connect() as connection:
        row = connection.execute(
            text("SELECT revision, updated_at FROM notebook_settings WHERE conversation_id = :id"),
            {"id": notebook_id},
        ).one_or_none()
    return None if row is None else (row[0], row[1])


def test_lens_values_and_snapshot_defaults() -> None:
    assert NotebookSettings().lens == "balanced"
    assert LensSnapshot().schema_version == 1
    assert LensSnapshot().lens == "balanced"
    for value in ("engineering", "balanced", "implementation"):
        assert LearningPreferencesPatch(lens=value, expected_revision=0).lens == value
    with pytest.raises(ValidationError):
        LearningPreferencesPatch(lens="expert", expected_revision=0)
    with pytest.raises(ValidationError):
        LearningPreferencesPatch.model_validate({"lens": None, "expected_revision": 0})
    with pytest.raises(ValidationError):
        LearningPreferencesPatch.model_validate({"lens": "balanced", "expected_revision": 0, "level": "guru"})
    with pytest.raises(ValidationError):
        LearningPreferencesPatch.model_validate({"expected_revision": 0})
    with pytest.raises(ValidationError):
        NotebookSettingsPatch.model_validate({"expected_revision": 0})
    with pytest.raises(ValidationError):
        NotebookSettingsPatch.model_validate({"goal": None, "expected_revision": 0})


def test_saving_a_preference_makes_no_model_call(engine, monkeypatch) -> None:
    def explode(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("model call")

    monkeypatch.setattr(urllib.request, "urlopen", explode)
    notebook_id = _notebook(engine)
    with Session(engine) as session:
        saved = NotebookService(session).patch_settings(
            notebook_id, NotebookSettingsPatch(lens="balanced", expected_revision=0)
        )
    assert saved.lens == "balanced"
    print("saving a preference made no model call")


def test_lens_instruction_is_deterministic_and_has_no_fixture_identifiers() -> None:
    outputs = []
    for lens in ("engineering", "balanced", "implementation"):
        snapshot = LensSnapshot(lens=lens)
        text = render_lens_instruction(snapshot)
        assert text == render_lens_instruction(snapshot)
        assert all(name not in text for name in ("run_tick", "lens-queue", "Counter", "RetryableError", "queue", "push"))
        outputs.append(text)
    assert len(set(outputs)) == 3
    print("lens tail has no fixture identifiers")


def test_lens_tail_shares_the_missing_evidence_rule() -> None:
    sentence = "资料没有提供的设计理由、调用关系、并发保证、性能数值或执行结果，应说明资料不足。"
    scoped = "资料明确支持的保证可以解释，但不能扩大到未覆盖的对象或场景。"
    banned = "不要把语言运行时的原子性写成事实或推断。"
    rendered = [render_lens_instruction(LensSnapshot(lens=lens)) for lens in ("engineering", "balanced", "implementation")]
    assert all(sentence in text and scoped in text for text in rendered)
    assert all(banned not in text for text in rendered)
    assert len(set(rendered)) == 3
    print("three lens texts differ and the unconditional atomicity ban is gone")
    with pytest.raises(ValidationError):
        NotebookSettingsPut.model_validate({"goal": "x", "lens": "engineering"})
    with pytest.raises(ValidationError):
        NotebookSettingsPut.model_validate({"lens": None, "expected_revision": 0})


def test_missing_rows_read_defaults_and_write_nothing(engine) -> None:
    notebook_id = _notebook(engine)
    before = _counts(engine)
    with Session(engine) as session:
        notebook = NotebookService(session).read_settings(notebook_id)
        global_prefs = LearningPreferencesService(session).read()
    assert notebook.lens == "balanced"
    assert notebook.revision == 0
    assert notebook.goal == ""
    assert global_prefs.lens == "engineering"
    assert global_prefs.revision == 0
    assert _counts(engine) == before == (0, 0)


def test_patch_keeps_omitted_fields_and_noop_does_not_write(engine) -> None:
    notebook_id = _notebook(engine)
    with Session(engine) as session:
        saved = NotebookService(session).patch_settings(
            notebook_id,
            NotebookSettingsPatch(goal="保持目标", chat_mode="tutor", expected_revision=0),
        )
    assert saved.revision == 1
    assert saved.goal == "保持目标"
    assert saved.chat_mode == "tutor"
    assert saved.lens == "balanced"
    with engine.begin() as connection:
        connection.execute(
            text("UPDATE notebook_settings SET updated_at = :stamp WHERE conversation_id = :id"),
            {"stamp": "2000-01-01 00:00:00", "id": notebook_id},
        )
    with Session(engine) as session:
        again = NotebookService(session).patch_settings(
            notebook_id,
            NotebookSettingsPatch(goal="  保持目标  ", expected_revision=1),
        )
        switched = NotebookService(session).patch_settings(
            notebook_id,
            NotebookSettingsPatch(lens="implementation", expected_revision=1),
        )
    assert again.revision == 1
    assert again.goal == "保持目标"
    assert again.chat_mode == "tutor"
    assert _settings_stamp(engine, notebook_id)[0] == 2
    assert switched.lens == "implementation"
    assert switched.goal == "保持目标"
    assert switched.chat_mode == "tutor"
    with Session(engine) as session:
        prompt = NotebookService(session).settings_prompt(notebook_id)
        stored = session.get(NotebookSettingsTable, notebook_id)
    assert prompt is not None
    assert "implementation" not in prompt
    assert "lens" not in prompt.lower()
    assert "revision" not in stored.settings


def test_global_noop_skips_insert_and_later_change_persists(engine) -> None:
    before = _counts(engine)
    with Session(engine) as session:
        same = LearningPreferencesService(session).patch(
            LearningPreferencesPatch(lens="engineering", expected_revision=0)
        )
    assert same.lens == "engineering"
    assert same.revision == 0
    assert _counts(engine) == before
    with Session(engine) as session:
        changed = LearningPreferencesService(session).patch(
            LearningPreferencesPatch(lens="balanced", expected_revision=0)
        )
    assert changed.revision == 1
    with engine.begin() as connection:
        connection.execute(text("UPDATE learning_preferences SET updated_at = '2000-01-01 00:00:00'"))
    with Session(engine) as session:
        noop = LearningPreferencesService(session).patch(
            LearningPreferencesPatch(lens="balanced", expected_revision=1)
        )
        with pytest.raises(SettingsConflictError):
            LearningPreferencesService(session).patch(
                LearningPreferencesPatch(lens="balanced", expected_revision=0)
            )
    assert noop.revision == 1
    with engine.connect() as connection:
        stamp = connection.execute(text("SELECT revision, updated_at FROM learning_preferences")).one()
    assert tuple(stamp) == (1, "2000-01-01 00:00:00")
    with Session(engine) as session:
        assert LearningPreferencesService(session).read().lens == "balanced"


def test_stale_notebook_revision_does_not_retry(engine) -> None:
    notebook_id = _notebook(engine)
    with Session(engine) as session:
        NotebookService(session).patch_settings(
            notebook_id, NotebookSettingsPatch(lens="engineering", expected_revision=0)
        )
    with Session(engine) as session:
        with pytest.raises(SettingsConflictError) as caught:
            NotebookService(session).patch_settings(
                notebook_id, NotebookSettingsPatch(lens="implementation", expected_revision=0)
            )
    assert caught.value.code == "SETTINGS_CONFLICT"
    with Session(engine) as session:
        current = NotebookService(session).read_settings(notebook_id)
    assert current.lens == "engineering"
    assert current.revision == 1


def _race(calls: list) -> tuple[list, list]:
    barrier = threading.Barrier(len(calls))
    won: list = []
    lost: list = []

    def run(fn) -> None:
        barrier.wait()
        try:
            won.append(fn())
        except SettingsConflictError:
            lost.append("conflict")

    threads = [threading.Thread(target=run, args=(fn,)) for fn in calls]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(10)
        assert not thread.is_alive()
    return won, lost


def test_two_sessions_allow_one_notebook_winner(engine) -> None:
    notebook_id = _notebook(engine)

    def patch(lens: str):
        with Session(engine) as session:
            return NotebookService(session).patch_settings(
                notebook_id, NotebookSettingsPatch(lens=lens, expected_revision=0)
            )

    won, lost = _race([lambda: patch("engineering"), lambda: patch("implementation")])
    assert len(won) == 1
    assert lost == ["conflict"]
    with Session(engine) as session:
        current = NotebookService(session).read_settings(notebook_id)
    assert current.revision == 1
    assert current.lens == won[0].lens
    assert _counts(engine)[0] == 1


def test_two_sessions_allow_one_global_winner(engine) -> None:
    def patch(lens: str):
        with Session(engine) as session:
            return LearningPreferencesService(session).patch(
                LearningPreferencesPatch(lens=lens, expected_revision=0)
            )

    won, lost = _race([lambda: patch("balanced"), lambda: patch("implementation")])
    assert len(won) == 1
    assert lost == ["conflict"]
    with Session(engine) as session:
        current = LearningPreferencesService(session).read()
    assert current.revision == 1
    assert current.lens == won[0].lens


def test_put_without_lens_preserves_lens_and_loses_a_stale_race(engine, monkeypatch) -> None:
    notebook_id = _notebook(engine)
    with Session(engine) as session:
        NotebookService(session).patch_settings(
            notebook_id, NotebookSettingsPatch(lens="implementation", goal="旧目标", expected_revision=0)
        )
        kept = NotebookService(session).put_settings(
            notebook_id, NotebookSettingsPut(goal="新目标", level="beginner", chat_mode="tutor")
        )
    assert kept.lens == "implementation"
    assert kept.goal == "新目标"
    assert kept.level == "beginner"
    assert kept.revision == 2
    with Session(engine) as session:
        with pytest.raises(SettingsConflictError):
            NotebookService(session).put_settings(
                notebook_id,
                NotebookSettingsPut(goal="覆盖", lens="engineering", expected_revision=1),
            )
        current = NotebookService(session).read_settings(notebook_id)
    assert current.lens == "implementation"
    assert current.goal == "新目标"

    original_execute = Session.execute
    read_barrier = threading.Barrier(2)
    write_barrier = threading.Barrier(2)

    def execute_together(self, statement, *args, **kwargs):
        sql = str(statement).lower()
        if "notebook_settings" in sql and re.search(r"\bupdate\b", sql):
            write_barrier.wait(5)
        elif "notebook_settings" in sql and re.search(r"\bselect\b", sql):
            read_barrier.wait(5)
        return original_execute(self, statement, *args, **kwargs)

    monkeypatch.setattr(Session, "execute", execute_together)

    def put_goal():
        with Session(engine) as session:
            return NotebookService(session).put_settings(notebook_id, NotebookSettingsPut(goal="来自旧客户端"))

    def patch_lens():
        with Session(engine) as session:
            return NotebookService(session).patch_settings(
                notebook_id, NotebookSettingsPatch(lens="balanced", expected_revision=2)
            )

    won, lost = _race([put_goal, patch_lens])
    monkeypatch.setattr(Session, "execute", original_execute)
    assert len(won) == 1
    assert lost == ["conflict"]
    with Session(engine) as session:
        final = NotebookService(session).read_settings(notebook_id)
    assert final.revision == 3
    if final.lens == "balanced":
        assert final.goal == "新目标"
    else:
        assert final.lens == "implementation"
        assert final.goal == "来自旧客户端"


def test_missing_notebook_and_archived_write(engine) -> None:
    with Session(engine) as session:
        with pytest.raises(AgentRecordNotFound):
            NotebookService(session).patch_settings("missing", NotebookSettingsPatch(lens="balanced", expected_revision=0))
        notebook_id = AgentRepository(session).create_conversation(title="old").id
        AgentRepository(session).archive_conversation(notebook_id)
        with pytest.raises(NotebookArchivedError) as caught:
            NotebookService(session).put_settings(notebook_id, NotebookSettingsPut(goal="nope"))
    assert caught.value.code == "NOTEBOOK_ARCHIVED"
    assert _counts(engine)[0] == 0


def test_not_null_failure_rolls_back_and_is_not_a_conflict(engine) -> None:
    from datetime import datetime, timezone

    with Session(engine) as session:
        with pytest.raises(IntegrityError) as caught:
            session.execute(
                text("INSERT INTO learning_preferences (id, revision, updated_at) VALUES ('global', 0, '2020-01-01')")
            )
        assert is_unique_violation(caught.value) is False
        session.rollback()
        left = session.execute(text("SELECT COUNT(*) FROM learning_preferences")).scalar_one()
    assert int(left) == 0

    stamp = datetime(2020, 1, 1, tzinfo=timezone.utc)
    with Session(engine) as session:
        session.add(LearningPreferencesTable(id="global", lens="balanced", revision=1, updated_at=stamp))
        commit_session(session)
    with Session(engine) as session:
        session.add(LearningPreferencesTable(id="global", lens="implementation", revision=1, updated_at=stamp))
        with pytest.raises(SettingsConflictError):
            commit_session(session)
        left = session.execute(text("SELECT lens FROM learning_preferences")).scalar_one()
    assert left == "balanced"


def test_save_does_not_call_model_or_retrieval(engine, monkeypatch) -> None:
    def forbidden(*args, **kwargs):
        raise AssertionError("model or retrieval was called")

    monkeypatch.setattr("mo_api.adapters.model_gateway.gateway.ModelGateway.complete_recipe", forbidden)
    monkeypatch.setattr("mo_api.adapters.model_gateway.gateway.ModelGateway.complete_recipe_with_tools", forbidden)
    monkeypatch.setattr("mo_api.adapters.model_gateway.gateway.ModelGateway.complete_recipe_structured", forbidden)
    monkeypatch.setattr(NotebookService, "search", forbidden)
    notebook_id = _notebook(engine)
    with Session(engine) as session:
        NotebookService(session).patch_settings(
            notebook_id, NotebookSettingsPatch(lens="engineering", expected_revision=0)
        )
        LearningPreferencesService(session).patch(LearningPreferencesPatch(lens="implementation", expected_revision=0))


def test_global_preferences_carry_level_length_and_mode(tmp_path):
    from sqlmodel import Session, SQLModel, create_engine

    from mo_api.models.agent import ConversationCreateRequest
    from mo_api.models.learning_preferences import LearningPreferencesPatch
    from mo_api.services.conversation_service import ConversationService
    from mo_api.services.learning_preferences import LearningPreferencesService
    from mo_api.services.notebook_service import NotebookService

    engine = create_engine(f"sqlite:///{tmp_path / 'p.db'}")
    SQLModel.metadata.create_all(engine)
    with Session(engine) as session:
        service = LearningPreferencesService(session)
        first = service.read()
        assert (first.lens, first.level, first.response_length, first.chat_mode) == (
            "engineering", "intermediate", "default", "default")
        saved = service.patch(LearningPreferencesPatch(level="expert", chat_mode="tutor", expected_revision=0))
        assert saved.revision == 1 and saved.level == "expert" and saved.lens == "engineering"
        saved = service.patch(LearningPreferencesPatch(response_length="shorter", expected_revision=1))
        assert saved.revision == 2 and saved.level == "expert" and saved.response_length == "shorter"
    created = ConversationService(engine=engine, runtime_factory=lambda repo: None).create(ConversationCreateRequest(title="nb"))
    with Session(engine) as session:
        settings = NotebookService(session).get_settings(created.id)
    assert (settings.lens, settings.level, settings.response_length, settings.chat_mode) == (
        "engineering", "expert", "shorter", "tutor")

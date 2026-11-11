from types import SimpleNamespace

from mo_api.repro import paper_bridge as bridge


async def test_paper_metric_requires_cited_enabled_chunk(monkeypatch):
    chunk = SimpleNamespace(id="paper-chunk", chunk_index=2, text="Test accuracy: 91.2%.", meta={"page": 4})
    source = SimpleNamespace(ordinal=1, kind="paper", meta={}, title="Verified paper title")
    evidence_id = bridge.CHUNK_EVIDENCE_PREFIX + chunk.id
    monkeypatch.setattr(bridge._NotebookReader, "enabled_chunks", lambda self, notebook_id: [(chunk, source)])

    async def fake_ask(reader, notebook_id, question):
        assert isinstance(reader, bridge._NotebookReader)
        assert notebook_id == "attached-notebook" and "accuracy" in question
        return {"status": "ok", "answer": "Accuracy: 99.9%.", "evidence_ids": [evidence_id],
                "results": [{"ref": "S1.3", "quote": "Test accuracy: 91.2%.", "location": {"page": 99}},
                            {"ref": "S1.3", "quote": "Accuracy: 99.9%."},
                            {"ref": "S2.3", "quote": "Test accuracy: 91.2%."}]}

    monkeypatch.setattr(bridge, "ask_papers", fake_ask)
    claims, error = await bridge.paper_claims(SimpleNamespace(notebook_id="attached-notebook"), "accuracy")
    assert error is None
    assert [(c["value"], c["ref"], c["evidence_id"], c["location"]) for c in claims] == [
        (91.2, "S1.3", evidence_id, {"page": 4})
    ]


async def test_paper_metric_fallback_preserves_error_category(monkeypatch):
    async def fake_ask(*args):
        return {"status": "fallback", "reason": "PAPERQA_ERROR:private adapter detail", "answer": "Accuracy 98"}

    monkeypatch.setattr(bridge, "ask_papers", fake_ask)
    claims, error = await bridge.paper_claims(SimpleNamespace(notebook_id="attached-notebook"), "")
    assert not claims and error.startswith("PAPERQA_ERROR") and "private" not in error
    claims, error = await bridge.paper_claims(SimpleNamespace(notebook_id=None), "")
    assert not claims and error.startswith("NOTEBOOK_REQUIRED")


async def test_paper_metric_scope_and_table_rows_follow_source(monkeypatch):
    source_text = "| Model | Accuracy (%) |\n|---|---|\n| Baseline | 84.2 |"
    rows = [
        (SimpleNamespace(id="target", chunk_index=0, text=source_text, meta={"page": 8}),
         SimpleNamespace(kind="paper", ordinal=1, meta={"paper_key": "arxiv:1801.00001"}, title="Target", url=None)),
        (SimpleNamespace(id="other", chunk_index=0, text=source_text, meta={"page": 2}),
         SimpleNamespace(kind="paper", ordinal=2, meta={"paper_key": "arxiv:1801.00002"}, title="Other", url=None)),
    ]
    monkeypatch.setattr(bridge._NotebookReader, "_read", lambda self, *args: rows)

    async def fake_ask(reader, notebook_id, question):
        assert [source.title for _, source in reader.enabled_chunks(notebook_id)] == ["Target"]
        return {"status": "ok",
                "evidence_ids": [bridge.CHUNK_EVIDENCE_PREFIX + chunk.id for chunk, _ in rows],
                "results": [{"ref": f"S{i}.1", "quote": " ".join(source_text.split())} for i in (1, 2)]}

    monkeypatch.setattr(bridge, "ask_papers", fake_ask)
    run = SimpleNamespace(notebook_id="attached-notebook", paper_ref="https://arxiv.org/pdf/1801.00001")
    claims, error = await bridge.paper_claims(run, "accuracy")
    assert error is None
    assert [(c["source_title"], c["setting"], c["value"], c["percent"]) for c in claims] == [
        ("Target", "Baseline", 84.2, True)
    ]

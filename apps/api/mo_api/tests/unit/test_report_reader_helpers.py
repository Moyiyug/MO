"""2026-10-12: frozen evidence for non-v2 snapshots + per-chapter cited refs."""

from __future__ import annotations

from types import SimpleNamespace

from mo_api.services.reader_report_pipeline import attach_cited_evidence, frozen_evidence_manifest


def test_frozen_evidence_manifest_freezes_excerpts():
    items = [SimpleNamespace(id="e1", quote_or_summary="a"), SimpleNamespace(id="e2", quote_or_summary="b")]
    assert frozen_evidence_manifest(items) == {
        "evidence": [{"id": "e1", "quote_or_summary": "a"}, {"id": "e2", "quote_or_summary": "b"}]
    }
    assert frozen_evidence_manifest([]) is None


def test_attach_cited_evidence_uses_each_chapters_own_packet_numbering():
    class Section(SimpleNamespace):
        def model_copy(self, update):
            return Section(**{**self.__dict__, **update})

    class Snapshot(SimpleNamespace):
        def model_copy(self, update):
            return Snapshot(**{**self.__dict__, **update})

    snapshot = Snapshot(sections=[Section(key="conclusion"), Section(key="decision_path")])
    packets = {
        "conclusion": SimpleNamespace(evidence=[SimpleNamespace(reader_ref="E01", evidence_id="x")]),
        "decision_path": SimpleNamespace(evidence=[
            SimpleNamespace(reader_ref="E01", evidence_id="y"),
            SimpleNamespace(reader_ref="E01", evidence_id="dup"),
        ]),
    }
    out = attach_cited_evidence(snapshot, packets)
    assert [(r.ref, r.evidence_id) for r in out.sections[0].cited_evidence] == [("E01", "x")]
    assert [(r.ref, r.evidence_id) for r in out.sections[1].cited_evidence] == [("E01", "y")]


def test_citation_footnotes_number_sources_report_wide() -> None:
    from types import SimpleNamespace

    from mo_api.services.report_publication import markdown_with_citation_footnotes

    s1 = SimpleNamespace(markdown="A 很快 [E01]，B 慢 [E02] [E09]。", cited_evidence=[
        SimpleNamespace(ref="E01", evidence_id="ev-a"), SimpleNamespace(ref="E02", evidence_id="ev-b")])
    s2 = SimpleNamespace(markdown="同一来源 [E01]。\n\n查看 2 条依据", cited_evidence=[
        SimpleNamespace(ref="E01", evidence_id="ev-b")])
    snap = SimpleNamespace(sections=[s1, s2])
    ev = {"ev-a": SimpleNamespace(quote_or_summary="quote a", source_uri="https://a.example")}
    out = markdown_with_citation_footnotes(s1.markdown + "\n\n" + s2.markdown, snap, ev)
    assert "A 很快[^1]，B 慢[^2]。" in out
    assert "同一来源[^2]。" in out  # local E01 in section 2 is global source 2
    assert "查看 2 条依据" not in out
    assert "[^1]: 英文原文摘录：quote a — <https://a.example>" in out and "[^2]: 证据 ev-b" in out

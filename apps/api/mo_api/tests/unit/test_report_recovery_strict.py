from types import SimpleNamespace

from mo_api.services import slot_report as sr
from mo_api.services.reader_report_pipeline import strict_gap_fallback


def _doc(texts):
    block = SimpleNamespace(sentences=[SimpleNamespace(text=t) for t in texts])
    return SimpleNamespace(section_key="conclusion", blocks=[block])


def test_strict_fallback_swaps_unsupported_model_sentences(monkeypatch):
    docs = {"conclusion": _doc(["模型句A。", "模型句B。", "模板句。"])}
    slot = SimpleNamespace(slot_id="s1", refs=["e1"])
    plan = SimpleNamespace(chapters={"conclusion": SimpleNamespace(slots=[slot])})
    monkeypatch.setattr(sr, "_sentences", lambda s: [SimpleNamespace(text="证据模板。")])
    traces = [
        sr.SentenceTrace("conclusion", "模型句A。", ["s1"], "llm"),
        sr.SentenceTrace("conclusion", "模型句B。", ["s1"], "llm"),
    ]
    claims = [
        SimpleNamespace(claim_key="a", section_key="conclusion", text="模型句A。"),
        SimpleNamespace(claim_key="b", section_key="conclusion", text="模型句B。"),
        SimpleNamespace(claim_key="c", section_key="conclusion", text="模板句。"),
    ]
    verdicts = {"a": "insufficient", "b": "supported", "c": "insufficient"}
    assert strict_gap_fallback(claims, verdicts, traces, docs, plan) == 1
    texts = [s.text for s in docs["conclusion"].blocks[0].sentences]
    assert texts == ["证据模板。", "模型句B。", "模板句。"]
    assert traces[0].source == "replaced"

"""PaperQA 适配器单元测试（PRD F-006）。"""

from __future__ import annotations

import inspect

import pytest

from mo_api.adapters.paper_research import PaperQAAdapter, PaperResearchError
from mo_api.models.model import ModelRole


class _FakeProfile:
    id = "fake"
    provider = "openai"
    model_name = "gpt-test"
    api_key_env = "OPENAI_API_KEY"
    base_url_env = None


class _FakeStore:
    def resolve_api_key(self, profile):
        return "test-key"

    def resolve_base_url(self, profile):
        return None


class _FakeGateway:
    store = _FakeStore()

    def select(self, **kwargs):
        return _FakeProfile()

    def resolve_role(self, role):
        return _FakeProfile()


class _FakeContext:
    text = "paper excerpt about RAG"
    name = "demo.pdf"


class _FakeSession:
    answer = "RAG summary"
    contexts = [_FakeContext()]


class _FakeDocs:
    async def aadd(self, path, settings=None, *, embedding_model=None, **kwargs):
        return None

    async def aquery(self, question, settings=None, *, embedding_model=None, **kwargs):
        return _FakeSession()


@pytest.mark.asyncio
async def test_paperqa_adapter_maps_contexts(monkeypatch, tmp_path) -> None:
    pdf = tmp_path / "demo.pdf"
    pdf.write_text("demo", encoding="utf-8")

    fake_paperqa = type(
        "paperqa",
        (),
        {
            "Docs": _FakeDocs,
            "Settings": lambda **kwargs: object(),
        },
    )
    monkeypatch.setitem(__import__("sys").modules, "paperqa", fake_paperqa)
    monkeypatch.setattr(
        "mo_api.adapters.paper_research.paperqa_adapter.get_settings",
        lambda: type("S", (), {"paper_index_dir": str(tmp_path / "idx")})(),
    )

    adapter = PaperQAAdapter(model_gateway=_FakeGateway())
    result = await adapter.query_papers(
        [str(pdf)], question="summarize", task_id="t1"
    )

    assert result.answer == "RAG summary"
    assert len(result.contexts) == 1
    assert "RAG" in result.contexts[0].text


class _FailingDocs(_FakeDocs):
    async def aadd(self, path, settings=None, *, embedding_model=None, **kwargs):
        raise RuntimeError(
            "Client error '429 Too Many Requests' for url "
            "'https://api.semanticscholar.org/graph/v1/paper/search'"
        )


@pytest.mark.asyncio
async def test_all_documents_failing_raises_with_code(monkeypatch, tmp_path) -> None:
    pdf = tmp_path / "demo.pdf"
    pdf.write_text("demo", encoding="utf-8")

    fake_paperqa = type(
        "paperqa",
        (),
        {
            "Docs": _FailingDocs,
            "Settings": lambda **kwargs: object(),
        },
    )
    monkeypatch.setitem(__import__("sys").modules, "paperqa", fake_paperqa)
    monkeypatch.setattr(
        "mo_api.adapters.paper_research.paperqa_adapter.get_settings",
        lambda: type("S", (), {"paper_index_dir": str(tmp_path / "idx")})(),
    )

    adapter = PaperQAAdapter(model_gateway=_FakeGateway())
    with pytest.raises(
        PaperResearchError,
        match="PAPERQA_ALL_DOCUMENTS_FAILED:METADATA_RATE_LIMITED",
    ) as caught:
        await adapter.query_papers([str(pdf)], question="q", task_id="t1")
    message = str(caught.value)
    assert str(pdf) not in message
    assert "semanticscholar" not in message
    assert "api_key" not in message


@pytest.mark.asyncio
async def test_settings_disable_doc_details_by_default(monkeypatch, tmp_path) -> None:
    pdf = tmp_path / "demo.pdf"
    pdf.write_text("demo", encoding="utf-8")
    captured: dict[str, object] = {}

    def fake_settings(**kwargs):
        captured.update(kwargs)
        return object()

    fake_paperqa = type(
        "paperqa",
        (),
        {
            "Docs": _FakeDocs,
            "Settings": fake_settings,
        },
    )
    monkeypatch.setitem(__import__("sys").modules, "paperqa", fake_paperqa)
    monkeypatch.setattr(
        "mo_api.adapters.paper_research.paperqa_adapter.get_settings",
        lambda: type("S", (), {"paper_index_dir": str(tmp_path / "idx")})(),
    )

    adapter = PaperQAAdapter(model_gateway=_FakeGateway())
    await adapter.query_papers([str(pdf)], question="q", task_id="t1")

    assert captured["parsing"]["use_doc_details"] is False
    # Text-only parsing: image enrichment would call a vision LLM MO does not route.
    assert captured["parsing"]["multimodal"] is False
    assert captured["prompts"]["system"].startswith("你是严谨的论文精读助手")
    assert "quote" in captured["prompts"]["summary_json_system"]


@pytest.mark.asyncio
async def test_paperqa_adapter_not_installed(monkeypatch) -> None:
    monkeypatch.delitem(__import__("sys").modules, "paperqa", raising=False)

    def _raise_import(*args, **kwargs):
        raise ImportError("no paperqa")

    monkeypatch.setitem(
        __import__("sys").modules,
        "paperqa",
        type("paperqa", (), {"Docs": _raise_import, "Settings": _raise_import})(),
    )
    # Force re-import path by deleting cached module references - adapter imports inside method
    adapter = PaperQAAdapter(model_gateway=_FakeGateway())

    # Patch import inside method
    import builtins

    real_import = builtins.__import__

    def fake_import(name, *args, **kwargs):
        if name == "paperqa":
            raise ImportError("no paperqa")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", fake_import)

    with pytest.raises(PaperResearchError, match="not installed"):
        await adapter.query_papers(["/tmp/x.pdf"], question="q", task_id="t1")


@pytest.mark.asyncio
async def test_paperqa_adapter_sanitizes_errors(monkeypatch, tmp_path) -> None:
    pdf = tmp_path / "demo.pdf"
    pdf.write_text("demo", encoding="utf-8")

    class _BoomDocs:
        async def aadd(self, path, settings=None, *, embedding_model=None, **kwargs):
            return None

        async def aquery(self, question, settings=None, *, embedding_model=None, **kwargs):
            raise RuntimeError("api_key=secret123 token=ghp_abc")

    fake_paperqa = type(
        "paperqa",
        (),
        {
            "Docs": _BoomDocs,
            "Settings": lambda **kwargs: object(),
        },
    )
    monkeypatch.setitem(__import__("sys").modules, "paperqa", fake_paperqa)
    monkeypatch.setattr(
        "mo_api.adapters.paper_research.paperqa_adapter.get_settings",
        lambda: type("S", (), {"paper_index_dir": str(tmp_path / "idx")})(),
    )

    adapter = PaperQAAdapter(model_gateway=_FakeGateway())
    with pytest.raises(PaperResearchError) as exc:
        await adapter.query_papers([str(pdf)], question="q", task_id="t1")
    assert "secret123" not in str(exc.value)
    assert "[REDACTED]" in str(exc.value)


class _RoleProfile:
    def __init__(self, provider: str, model_name: str) -> None:
        self.provider = provider
        self.model_name = model_name


class _RoleGateway:
    def __init__(self, thinking: _RoleProfile) -> None:
        self.thinking = thinking
        self.roles: list[object] = []

    def resolve_role(self, role):
        self.roles.append(role)
        return self.thinking


def test_llm_model_string_uses_thinking_role() -> None:
    gateway = _RoleGateway(_RoleProfile("deepseek", "deepseek-flash"))
    adapter = PaperQAAdapter(model_gateway=gateway)

    llm_str = adapter._llm_model_string()

    assert llm_str == "deepseek/deepseek-flash"
    assert gateway.roles == [ModelRole.THINKING]


def test_llm_model_string_follows_role_slot() -> None:
    adapter = PaperQAAdapter(
        model_gateway=_RoleGateway(_RoleProfile("deepseek", "deepseek-v4-pro"))
    )
    assert adapter._llm_model_string() == "deepseek/deepseek-v4-pro"

    adapter = PaperQAAdapter(
        model_gateway=_RoleGateway(_RoleProfile("openai", "gpt-test"))
    )
    assert adapter._llm_model_string() == "openai/gpt-test"


def test_build_llm_config_uses_provider_not_model_name() -> None:
    adapter = PaperQAAdapter(model_gateway=_RoleGateway(_RoleProfile("x", "y")))
    for model in ("deepseek/deepseek-flash", "deepseek/deepseek-v4-pro"):
        config = adapter._build_llm_config(model)
        assert config["max_input_tokens"] == 1_000_000
        assert config["max_output_tokens"] == 384_000
        (entry,) = config["model_list"]
        assert entry["model_name"] == model
        assert entry["litellm_params"]["model"] == model
        # Keys come from DEEPSEEK_API_KEY in the environment, never the config.
        assert "api_key" not in entry["litellm_params"]
    assert adapter._build_llm_config("openai/gpt-4o") == {}
    assert adapter._build_llm_config("deepseek-flash") == {}


def test_paperqa_request_path_has_no_hardcoded_flash_alias() -> None:
    llm_src = inspect.getsource(PaperQAAdapter._llm_model_string)
    config_src = inspect.getsource(PaperQAAdapter._build_llm_config)
    assert "deepseek-v4-flash" not in llm_src
    assert "deepseek-v4-flash" not in config_src
    assert 'select(' not in llm_src
    assert "deepseek-v4" not in config_src

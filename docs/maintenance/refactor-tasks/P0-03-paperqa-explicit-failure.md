# P0-03 PaperQA 全部失败时抛错，默认关闭元数据查询

> 阶段：P0。对应：主文档 ARCH-009。前置：无。规模：S。

## 1. 目标

1. 所有文档 `aadd` 都失败时，`PaperQAAdapter.query_papers` 抛 `PaperResearchError`（带诊断码），不再返回空答案。
2. 默认关闭 paper-qa 的论文元数据查询（`parsing.use_doc_details=False`），避免 Semantic Scholar/Crossref 限流（429）导致失败；可通过新配置 `PAPERQA_USE_DOC_DETAILS=true` 开启。

## 2. 背景

- `apps/api/mo_api/adapters/paper_research/paperqa_adapter.py:209-223`：逐个 `aadd`，异常只记 warning 并计数；全部失败时 `return PaperAnswer(answer="", contexts=[])`。
- `:201-207` 构造 `Settings(...)`，没有 `parsing` 参数，paper-qa 默认会联网查元数据。2026-10-09 实测因 `api.semanticscholar.org` 返回 429 而失败，关闭元数据后通过。
- 调用方 `apps/api/mo_api/workflows/nodes/paper_research.py:115-130` 已经会捕获 `PaperResearchError`，记录为 `failed=True` 的答案记录并带 `warning`。所以抛错后下游会显示失败，而不是“没有论文证据”。

## 3. 要改的文件

| 文件 | 改动 |
|---|---|
| `apps/api/mo_api/config.py` | `Settings` 新增 `paperqa_use_doc_details: bool = False` |
| `apps/api/mo_api/adapters/paper_research/paperqa_adapter.py` | `Settings(...)` 增加 `parsing={"use_doc_details": settings.paperqa_use_doc_details}`；全部失败时抛错 |
| `.env.example`、`README.md` | 新增 `PAPERQA_USE_DOC_DETAILS` 说明 |
| `apps/api/mo_api/tests/conftest.py` | 若有集中构造 Settings 字典的位置（如 `:293` 附近 `web_search_retriever`），同样补上新字段默认值 |
| `apps/api/mo_api/tests/unit/test_paperqa_adapter.py` | 新增 2 个测试 |

## 4. 逐步修改

1. `config.py`：在 `paper_index_dir` 附近加：

```python
    # paper-qa 是否联网查询论文元数据（Semantic Scholar/Crossref）。默认关闭，避免 429 限流。
    paperqa_use_doc_details: bool = False
```

2. `paperqa_adapter.py` 中 `pqa_settings = Settings(...)` 改为：

```python
        pqa_settings = Settings(
            llm=llm,
            summary_llm=llm,
            embedding=pqa_embedding,
            llm_config=llm_config if llm_config else None,
            summary_llm_config=llm_config if llm_config else None,
            parsing={"use_doc_details": bool(getattr(settings, "paperqa_use_doc_details", False))},
        )
```

   （用 `getattr` 是因为既有单测会用一个只含 `paper_index_dir` 的假 settings 对象替换 `get_settings`。）

3. 记录失败原因并在全部失败时抛错：

```python
        docs = Docs()
        failed = 0
        failure_codes: list[str] = []
        for path in doc_paths:
            try:
                await docs.aadd(path, settings=pqa_settings, embedding_model=embedding_model)
            except Exception as exc:
                logger.warning("paperqa aadd failed for %s: %s", path, _sanitize_error(str(exc)))
                failed += 1
                failure_codes.append(_doc_failure_code(exc))

        if failed == len(doc_paths):
            codes = ",".join(sorted(set(failure_codes)))
            raise PaperResearchError(f"PAPERQA_ALL_DOCUMENTS_FAILED:{codes}")
```

   新增模块级函数：

```python
def _doc_failure_code(exc: BaseException) -> str:
    text = str(exc).lower()
    if "429" in text or "too many requests" in text or "rate limit" in text:
        return "METADATA_RATE_LIMITED"
    if "403" in text and "quota" in text:
        return "EMBEDDING_QUOTA_EXHAUSTED"
    if "embedding" in text:
        return "EMBEDDING_FAILED"
    return "DOCUMENT_ADD_FAILED"
```

4. `.env.example` 的“论文 / 网络研究”段加：

```
# paper-qa 是否联网查询论文元数据（Semantic Scholar/Crossref）。默认 false；
# 开启后建议同时配置 SEMANTIC_SCHOLAR_API_KEY，否则容易被 429 限流。
PAPERQA_USE_DOC_DETAILS=false
```

   `README.md` 的配置表加一行同义说明。

## 5. 不要改动

- `aquery` 的异常处理（`:225-232`）。
- `_resolve_embedding_model` 与 embedding 相关逻辑（P0-04 处理）。
- `workflows/nodes/paper_research.py`（它已正确处理异常）。
- `scripts/verify_paperqa_e2e.py`（P0-04 处理）。

## 6. 测试

在 `test_paperqa_adapter.py` 参照 `test_paperqa_adapter_maps_contexts`（`:58-84`）的 fake 写法新增：

```python
class _FailingDocs(_FakeDocs):
    async def aadd(self, path, settings=None, *, embedding_model=None):
        raise RuntimeError("Client error '429 Too Many Requests' for url 'https://api.semanticscholar.org/...'")


@pytest.mark.asyncio
async def test_all_documents_failing_raises_with_code(monkeypatch, tmp_path):
    # 同 maps_contexts 的 monkeypatch，Docs 换成 _FailingDocs
    ...
    with pytest.raises(PaperResearchError, match="PAPERQA_ALL_DOCUMENTS_FAILED:METADATA_RATE_LIMITED"):
        await adapter.query_papers([str(pdf)], question="q", task_id="t1")


@pytest.mark.asyncio
async def test_settings_disable_doc_details_by_default(monkeypatch, tmp_path):
    captured = {}
    def fake_settings(**kwargs):
        captured.update(kwargs)
        return object()
    # Settings 换成 fake_settings，其余同 maps_contexts
    ...
    await adapter.query_papers([str(pdf)], question="q", task_id="t1")
    assert captured["parsing"] == {"use_doc_details": False}
```

运行：

```bash
apps/api/.venv/bin/python -m pytest -q -p no:cacheprovider apps/api/mo_api/tests/unit/test_paperqa_adapter.py apps/api/mo_api/tests/unit/test_paper_research_node.py
```

然后全量离线回归。

可选真实验证（需要人确认，会产生少量费用）：`apps/api/.venv/bin/python scripts/verify_paperqa_e2e.py`（需要 `QWEN_API_KEY`、`DEEPSEEK_API_KEY`）。

## 7. 验收清单

- [ ] 全部文档失败时抛 `PaperResearchError`，消息以 `PAPERQA_ALL_DOCUMENTS_FAILED:` 开头且不含 URL 中的密钥或绝对路径。
- [ ] 默认 `parsing.use_doc_details=False`。
- [ ] 新配置在 `.env.example` 与 README 有说明。
- [ ] 全量离线回归通过。

## 8. 回滚

单提交回退。配置项删除即恢复原行为。

## 9. Grok Build 提示词

```text
你在仓库 MO（后端 apps/api/mo_api）。任务 P0-03：PaperQA 不得在全部文档失败时静默返回空答案，并默认关闭论文元数据联网查询。

步骤：
1. apps/api/mo_api/config.py 的 Settings 增加字段 paperqa_use_doc_details: bool = False（加中文注释说明默认关闭以避免 Semantic Scholar 429）。若 apps/api/mo_api/tests/conftest.py 中有集中列出 Settings 字段默认值的字典，同步加入该字段。
2. apps/api/mo_api/adapters/paper_research/paperqa_adapter.py：
   a. 构造 paperqa Settings 时增加 parsing={"use_doc_details": bool(getattr(settings, "paperqa_use_doc_details", False))}。
   b. 新增模块级函数 _doc_failure_code(exc) -> str：含 429/too many requests/rate limit 返回 METADATA_RATE_LIMITED；含 403 且含 quota 返回 EMBEDDING_QUOTA_EXHAUSTED；含 embedding 返回 EMBEDDING_FAILED；否则 DOCUMENT_ADD_FAILED。
   c. aadd 循环里收集失败码；当全部文档失败时，raise PaperResearchError(f"PAPERQA_ALL_DOCUMENTS_FAILED:{','.join(sorted(set(codes)))}")，删除原来的 return PaperAnswer(answer="", contexts=[])（仅这一处；doc_paths 为空时的提前返回保持不变）。日志里的异常文本先经过已有的 _sanitize_error。
3. .env.example 的“论文 / 网络研究”段增加 PAPERQA_USE_DOC_DETAILS=false 及两行中文注释；README.md 配置表加一行说明。
4. 在 apps/api/mo_api/tests/unit/test_paperqa_adapter.py 参照 test_paperqa_adapter_maps_contexts 的 fake 写法新增两个测试：全部失败（aadd 抛含 429 的异常）时抛 PaperResearchError 且消息含 METADATA_RATE_LIMITED；默认传给 Settings 的 parsing 为 {"use_doc_details": False}。
5. 不要修改 aquery 的异常处理、embedding 解析逻辑、workflows/nodes/paper_research.py、scripts/verify_paperqa_e2e.py。
6. 运行全量离线测试 apps/api/.venv/bin/python -m pytest -q -m "not live_model" -p no:cacheprovider（Windows 用 apps/api/.venv/Scripts/python.exe），通过后给出改动摘要。不要运行 live 测试或真实脚本。
```

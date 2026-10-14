# P5-03 arXiv 来源：元数据、关键词搜索、全文地址

> 设计：[../2026-10-14-paper-research-design.md](../2026-10-14-paper-research-design.md)。分支：`feature/p5-papers`。代码根目录 `apps/api/mo_api/`。
> 对应：设计 §7.1 表格第一行。前置：P5-02。规模：S（1 个提交）。
> **测试规则：**CI 额度用完了，只在本地跑本任务 §6 的相关测试；全套只在阶段结束或合并前跑（设计 §12）。测试一律离线（respx / 假网关 / 假嵌入），不发起真实网络或付费调用。

## 1. 目标
实现 `ArxivSource(PaperSource)`，注册名 `"arxiv"`：按 arXiv 号取元数据、关键词搜索、探测、给出全文原始内容（HTML 优先，PDF 兜底，**只下载，不解析**；解析在 P5-09）。

## 2. 背景
- API：`http://export.arxiv.org/api/query`，返回 Atom XML。参数：`id_list=1603.09320,1702.08734`，或 `search_query=all:"hnsw"+AND+all:graph&start=0&max_results=10&sortBy=relevance`。
- 解析用标准库 `xml.etree.ElementTree`，命名空间 `{http://www.w3.org/2005/Atom}`、`{http://arxiv.org/schemas/atom}`。
- 每个 `<entry>`：`id`（`http://arxiv.org/abs/1603.09320v4`）、`title`、`summary`、`published`（年份取前 4 位）、`author/name`、`arxiv:doi`、`arxiv:journal_ref`（有则 `venue=journal_ref`、`venue_type="journal"`，否则 `venue="arXiv"`、`venue_type="preprint"`）、`category@term` → `concepts`。
- 空结果时 arXiv 也返回 200 和一个只有 `<title>Error</title>` 或无 entry 的 feed：返回空列表/None。
- 节流由 `SourceHttp` 负责（P5-02），这里不要自己 sleep。

## 3. 涉及文件
| 文件 | 改动 |
|---|---|
| `adapters/paper_sources/arxiv.py` | 新建 |
| `apps/api/mo_api/tests/fixtures/papers/``arxiv_hnsw.xml`、`arxiv_search_empty.xml` | 新建：手写的最小 Atom 样例（2 个 entry，其中一个带 journal_ref 和 doi） |
| `tests/unit/test_paper_source_arxiv.py` | 新建 |

## 4. 步骤（提交 1）
```python
API = "http://export.arxiv.org/api/query"

@register_source("arxiv")
class ArxivSource(PaperSource):
    name = "arxiv"
    async def probe(self) -> bool:            # id_list=1706.03762, max_results=1；200 且有 entry 即 True
    async def get_by_ids(self, ids): ...      # 没 arxiv_id 返回 None
    async def get_many(self, arxiv_ids: list[str]) -> list[PaperRecord]: ...  # 一次 id_list 最多 20 个
    async def search(self, query, limit=10): ...
    async def fulltext(self, record) -> tuple[str, str] | None:
        # 1) GET https://arxiv.org/html/<id>  200 且含 "<article" 或 "ltx_document" → ("arxiv_html", text)
        # 2) GET https://arxiv.org/pdf/<id>    200 且 content-type 含 pdf → ("pdf", base64 字符串)   accept_bytes=True
        # 3) 都不行 → None

def build_search_query(query: str) -> str:
    """'hnsw graph search' -> 'all:"hnsw graph search"'；带引号的短语保留；去掉 : ( ) 等 arXiv 语法字符。"""

def parse_feed(xml_text: str) -> list[PaperRecord]: ...
```
- `PaperRecord.sources=["arxiv"]`，`is_oa=True`，`pdf_url=https://arxiv.org/pdf/<id>`，`cited_by_count=None`（arXiv 不给）。
- 标题、摘要里的换行和多余空白合并成一个空格。

## 5. 不要碰
不在这里解析 HTML/PDF 内容。

## 6. 测试（respx 模拟 `export.arxiv.org` 和 `arxiv.org`；`SourceHttp` 注入假 sleep）
- `test_parse_feed_fields`：样例里两个 entry 的 arxiv_id（去版本号）、年份、作者、venue_type、doi。
- `test_search_query_escaping`：`'faiss: (gpu)'` → 不含 `:`、`(`。
- `test_search_empty_feed` → `[]`。
- `test_fulltext_prefers_html`、`test_fulltext_falls_back_to_pdf`、`test_fulltext_none_when_both_fail`（404 和 404）。
- `test_probe_false_on_connect_error`（respx `side_effect=httpx.ConnectError`；probe 返回 False 或由 registry 捕获——二选一，与 P5-02 的约定一致）。

```bash
apps/api/.venv/bin/python -m pytest -q -p no:cacheprovider apps/api/mo_api/tests/unit/test_paper_source_arxiv.py apps/api/mo_api/tests/unit/test_paper_source_layer.py
```

## 7. 验收
- [ ] 测试通过；`SOURCE_FACTORIES` 里有 `"arxiv"`。

## 8. 回滚
删除新增文件。

## 9. Grok Build 提示词
```text
任务 P5-03：按 docs/maintenance/refactor-tasks/P5-03-arxiv-source.md 实现 adapters/paper_sources/arxiv.py（Atom 解析、搜索、HTML→PDF 全文下载）、两个 XML 夹具和离线测试。不解析全文内容。提交 "P5-03: arXiv paper source"。
```

# P5-19 用户自己的论文库（后续步骤，暂不实施）

> 设计：[../2026-10-14-paper-research-design.md](../2026-10-14-paper-research-design.md) §13。分支：`feature/p5-papers`（或负责人指定的新分支）。代码根目录 `apps/api/mo_api/`。
> 前置：P5-17 验收通过，且负责人说“开始做论文库”。规模：M（4 个提交）。
> **在负责人明确开工之前不要动手。**P5-01～P5-17 期间只需保证：`SeedOrigin` 含 `user_paper`，`SOURCE_RELIABILITY["user_paper"] == 1.0`（P5-01、P5-08 已包含）。
> **测试规则：**CI 额度用完了，只在本地跑本任务 §6 的相关测试；全套只在本任务结束时跑。测试一律离线，不发起真实网络或付费调用。

## 1. 目标
用户可以用 arXiv 号、DOI、上传 PDF、粘贴 bibtex 把论文加进本实例的论文库。库里的论文会做成卡片；与本次仓库相关时**优先**入选（受保护），不相关时不硬塞。

## 2. 背景
- 来源接口：`adapters/paper_sources/base.py` 的 `PaperSource`、`registry.register_source`（P5-02）。
- 解析：bibtex 复用 `services/papers/repo_citations.py`（P5-06）；PDF 复用 `services/papers/fulltext.parse_pdf_base64`（P5-09）。
- 选篇：`services/papers/quality.py` 的受保护规则（P5-08）。
- 路由写法照现有 `routers/`（problem+json 错误，`rg -n "problem" apps/api/mo_api/routers | head`）。

## 3. 涉及文件
| 文件 | 改动 |
|---|---|
| `models/paper.py` | `PaperIds` 加 `local_id`（`"local:<sha256前16位>"`，key 优先级最低）；新增 `PaperLibraryEntry` |
| `storage/tables.py`、`storage/alembic/versions/0006_paper_library.py` | 新表 `paper_library_entries`（照 0005 先 has_table） |
| `storage/paper_library_repository.py` | 新建 |
| `services/papers/library.py` | 新建：add_by_arxiv / add_by_doi / add_pdf / add_bibtex / remove / list |
| `adapters/paper_sources/user_library.py` | 新建：`LocalLibrarySource`，注册名 `"user_library"` |
| `config.py` | `paper_scout_sources` 默认值最前面加 `"user_library"`；`paper_library_dir = "./runtime/papers/library"`；`paper_library_max_pdf_mb = 30` |
| `services/papers/quality.py` | user_paper 受保护的条件：S1 ≥ MIN_RELEVANCE |
| `services/papers/select.py` | 理由文案 “你的论文库：…” |
| `routers/paper_library.py`、`main.py` 注册路由 | 新建 |
| `apps/web/src/features/settings/`（以实际目录为准）下 `PaperLibrary*.tsx`；论文卡片“来自你的论文库”徽标 | 新建/改 |
| 对应测试文件 | 新建 |

## 4. 步骤
### 提交 1：模型 + 表 + 仓储
```python
class PaperLibraryEntry(BaseModel):
    id: str
    paper_key: str
    added_via: Literal["arxiv", "doi", "pdf", "bibtex"]
    title: str
    file_sha256: str | None = None
    tags: list[str] = Field(default_factory=list, max_length=10)
    note: str = Field(default="", max_length=300)
    created_at: datetime
```
表唯一约束 `paper_key`；重复添加返回已有条目，不报错。

### 提交 2：服务 + 来源
- `add_by_arxiv/doi`：通过 `SourceRegistry.first("get_by_ids", ...)` 补元数据；来源都不可用时仍保存条目（只有 id 和用户给的标题），元数据下次再补。
- `add_pdf(bytes, filename)`：校验 `%PDF-` 头和大小；sha256 命名存到 `paper_library_dir`；pypdf 取首页文本，标题取第一行非空文本（≤200 字）；文本中能找到 arXiv 号/DOI 时用它们作 key，否则 `local_id`；全文写进 `paper_records` 缓存。
- `add_bibtex(text)`：每个条目一条；有 eprint/doi 走前两条路径，否则只存标题（`local_id` = 标题规范化后的 sha256）。
- `LocalLibrarySource`：`probe()` 恒 True；`get_by_ids` 查库；`search(query, limit)` 在库内按标题/摘要/tags 词法打分（可选本地嵌入）；`fulltext()` 读本地 PDF；不发任何网络请求。
- 收集（P5-07）不用改：`user_library` 排在来源第一位，keyword 层自然会搜到；另外在 `collect_candidates` 开头加一步：库内与 anchor_terms 有命中的条目直接作为 `origin="user_paper"` 候选（这一处是本任务唯一改 collect.py 的地方，写进 §3 时补上）。

### 提交 3：API
- `GET /api/paper-library` → 列表；`POST /api/paper-library` body `{kind: "arxiv"|"doi"|"bibtex", value: str, tags?: [], note?: ""}`；`POST /api/paper-library/upload` multipart（只收 application/pdf，≤ `paper_library_max_pdf_mb`）；`DELETE /api/paper-library/{id}`（删条目，PDF 文件一并删除；已生成的卡片缓存保留）。
- 错误：非法 arXiv/DOI → 422；文件过大 → 413；不是 PDF → 415；均为 problem+json。

### 提交 4：前端
- 设置页“我的论文库”：列表（标题、来源方式、标签、删除按钮）+ 添加表单（选择方式、输入框/文件选择）。
- 论文章卡片：`origin === "user_paper"` 时显示“来自你的论文库”徽标。

## 5. 不要碰
不改旧 PaperQA 流程和 `paper_urls`；不把 `runtime/` 下的任何文件提交进仓库；上传文件不记录内容到日志。

## 6. 测试
- 仓储：`test_add_duplicate_returns_existing`、`test_local_id_key`。
- 服务：`test_add_arxiv_sources_down_still_saved`、`test_add_pdf_rejects_non_pdf_and_oversize`、`test_add_pdf_detects_arxiv_id_in_text`、`test_add_bibtex_multiple_entries`。
- 来源：`test_library_search_lexical`、`test_library_source_no_network`（respx 断言 0 次请求）。
- 选篇：`test_user_paper_protected_only_if_relevant`（相关 → 必入选，理由以“你的论文库”开头；无关 → 进 rejected_preview，原因 weak_relevance）。
- API：`test_library_crud`、`test_upload_413_415`。
- 前端：`library list add delete`、`user paper badge`。

```bash
apps/api/.venv/bin/python -m pytest -q -p no:cacheprovider -k "paper_library or user_library or paper_quality or paper_select" apps/api/mo_api/tests
# 本任务结束：后端、前端全套（见设计 §12）
```

## 7. 验收
- [ ] 测试通过；未开 `PAPER_SCOUT` 时论文库可正常增删查，但不影响报告；无关的库内论文不会进报告。

## 8. 回滚
撤销 4 个提交（迁移 0006 有 downgrade）。

## 9. Grok Build 提示词
```text
任务 P5-19（仅在负责人明确开工后）：按 docs/maintenance/refactor-tasks/P5-19-user-paper-library.md 实现用户论文库：模型/迁移 0006/仓储、library 服务与 LocalLibrarySource、API、前端，共 4 个提交，离线测试。库内论文仅在相关时受保护。提交 "P5-19 (n/4): ..."。
```

# P5-04 OpenAlex、Semantic Scholar、Crossref 来源与记录合并

> 设计：[../2026-10-14-paper-research-design.md](../2026-10-14-paper-research-design.md)。分支：`feature/p5-papers`。代码根目录 `apps/api/mo_api/`。
> 对应：设计 §7.1。前置：P5-03。规模：M（3 个提交，每个来源一个；合并函数放在提交 1）。
> **测试规则：**CI 额度用完了，只在本地跑本任务 §6 的相关测试；全套只在阶段结束或合并前跑（设计 §12）。测试一律离线（respx / 假网关 / 假嵌入），不发起真实网络或付费调用。

## 1. 目标
1. `OpenAlexSource`（主元数据 + 引用图 + 搜索），注册名 `"openalex"`。
2. `SemanticScholarSource`（补 `influentialCitationCount`、`publicationTypes`、引用图），注册名 `"semantic_scholar"`。
3. `CrossrefSource`（DOI 解析、venue、撤稿），注册名 `"crossref"`。
4. `merge_records(records) -> PaperRecord`：同一篇论文多来源结果的合并。

## 2. 背景（字段映射）
**OpenAlex**（`https://api.openalex.org`，有 `contact_email` 时加 `mailto=` 参数）：
- 取一篇：`/works/doi:<doi>`；arXiv：`/works?filter=ids.arxiv:<id>`。注意：OpenAlex 里 arXiv 论文常以 DOI `10.48550/arxiv.<id>` 出现，也试 `/works/doi:10.48550/arxiv.<id>`。
- 引用了谁：work 里的 `referenced_works`（W id 列表）→ `/works?filter=openalex_id:W1|W2|...&per-page=50`（一次最多 50 个）。
- 谁引用了它：`/works?filter=cites:<W>&sort=cited_by_count:desc&per-page=<limit>`。
- 搜索：`/works?search=<q>&per-page=10&filter=type:article|review|preprint`（`type` 过滤写法以官方文档为准，失败就去掉过滤）。
- 映射：`id`(尾部 W..)→openalex_id；`doi`；`ids.arxiv` 或 `locations[*].landing_page_url` 含 arxiv.org/abs →arxiv_id；`display_name`→title；`abstract_inverted_index`→还原成摘要（按位置排序拼词）；`publication_year`；`primary_location.source.display_name`→venue；`primary_location.source.type`（journal/conference/repository）→venue_type（repository→preprint）；`cited_by_count`；`is_retracted`；`open_access.is_oa`/`oa_url`；`concepts[*].display_name`（或 `topics`）前 12；`type` 放进 `publication_types`。
- `settings.openalex_api_key` 非空时加参数 `api_key`（日志里的 URL 已去掉 query string，不会泄露）；为空就匿名。
- probe：`/works?per-page=1`。

**Semantic Scholar**（`https://api.semanticscholar.org/graph/v1`；`settings.semantic_scholar_api_key` 非空时加 header `x-api-key`，**不打印**）：
- 取一篇：`/paper/arXiv:<id>` 或 `/paper/DOI:<doi>`，`fields=title,abstract,year,venue,citationCount,influentialCitationCount,publicationTypes,externalIds,isOpenAccess,openAccessPdf`。
- 引用：`/paper/<id>/references`、`/paper/<id>/citations`，`fields` 同上加前缀 `citedPaper.` / `citingPaper.` 的写法以官方文档为准，`limit=<limit>`。
- 搜索：`/paper/search?query=<q>&limit=10&fields=...`。
- probe：`/paper/arXiv:1706.03762?fields=title`。
- key 是用户可选配置（设计 §6.1），**不填是默认情况，必须能正常跑**。无 key 时 429 很常见：交给 `SourceHttp` 处理；本来源被 mark 为 rate_limited 后整个任务不再用它。
- 把 `influentialCitationCount` 存到哪里：存到 `PaperRecord.influential_citations`（设计 §5 已有这个字段，P5-01 应已建好；没有就在本任务补上）。

**Crossref**（`https://api.crossref.org/works/<doi>`，有邮箱时加 `mailto`）：
- 只实现 `get_by_ids`（要求有 doi）。映射：`message.title[0]`、`container-title[0]`→venue、`type`（journal-article→journal，proceedings-article→conference，posted-content→preprint）、`published.date-parts[0][0]`→year、`is-referenced-by-count`→cited_by_count、`update-to[*].type == "retraction"` 或 `relation` 里有 retraction → `is_retracted=True`。
- probe：`/works?rows=0`。

**merge_records**（放 `adapters/paper_sources/merge.py`）：
- 输入同一篇论文的多条记录（调用方保证同一篇）；`ids` 各字段取第一个非空；`title/abstract/venue/oa_url/pdf_url` 取第一个非空，但 `abstract` 取最长的；`year` 取最小（预印本年份）；`venue_type`：任一为 journal/conference 就取它；`cited_by_count`、`influential_citations` 取最大；`is_retracted`/`is_oa` 取或；`concepts`、`publication_types`、`sources` 求并保序。
- `same_paper(a, b) -> bool`：任一 id 相同，或 `normalize_title` 后 token Jaccard ≥ 0.9 且年份差 ≤ 2。

## 3. 涉及文件
| 文件 | 改动 |
|---|---|
| `adapters/paper_sources/openalex.py`、`semantic_scholar.py`、`crossref.py`、`merge.py` | 新建 |
| `models/paper.py` | 仅当 P5-01 漏了 `influential_citations` 时补上 |
| `apps/api/mo_api/tests/fixtures/papers/``openalex_work.json`、`openalex_cites.json`、`s2_paper.json`、`s2_citations.json`、`crossref_work.json`、`crossref_retracted.json` | 新建：**手写的最小样例**（只保留会用到的字段） |
| `tests/unit/test_paper_source_openalex.py`、`test_paper_source_s2.py`、`test_paper_source_crossref.py`、`test_paper_merge.py` | 新建 |

## 4. 步骤
- 提交 1：`merge.py` + `openalex.py` + 测试（含 `abstract_inverted_index` 还原）。
- 提交 2：`semantic_scholar.py` + 测试（含 api key 只进 header、不进日志）。
- 提交 3：`crossref.py` + 测试（含撤稿）。

## 5. 不要碰
不改 P5-02 的 `SourceHttp` 行为。

## 6. 测试
- OpenAlex：`test_inverted_index_to_abstract`、`test_map_work_fields`、`test_arxiv_lookup_tries_datacite_doi`、`test_citations_sorted_and_limited`、`test_references_batches_of_50`。
- S2：`test_map_paper_fields`、`test_api_key_header_not_logged`（caplog）、`test_429_marks_rate_limited`（通过 registry.first）。
- Crossref：`test_map_types`、`test_retraction_flag`、`test_no_doi_returns_none`。
- 合并：`test_merge_prefers_journal_and_max_citations`、`test_same_paper_by_title`、`test_same_paper_different_years_false`。

```bash
apps/api/.venv/bin/python -m pytest -q -p no:cacheprovider apps/api/mo_api/tests/unit/test_paper_source_openalex.py apps/api/mo_api/tests/unit/test_paper_source_s2.py apps/api/mo_api/tests/unit/test_paper_source_crossref.py apps/api/mo_api/tests/unit/test_paper_merge.py apps/api/mo_api/tests/unit/test_paper_models.py
```

## 7. 验收
- [ ] 测试通过；四个来源都在 `SOURCE_FACTORIES` 里；任何日志里都没有 api key。

## 8. 回滚
删除新增文件，撤销 `models/paper.py` 的字段。

## 9. Grok Build 提示词
```text
任务 P5-04：按 docs/maintenance/refactor-tasks/P5-04-openalex-s2-crossref-sources.md 实现 OpenAlex / Semantic Scholar / Crossref 三个来源和 merge_records，三个提交，每个带离线 respx 测试和手写 JSON 夹具。API key 只放 header，不进日志。提交 "P5-04 (n/3): ..."。
```

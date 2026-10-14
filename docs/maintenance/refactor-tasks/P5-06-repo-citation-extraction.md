# P5-06 从仓库里抽取论文引用（纯函数）

> 设计：[../2026-10-14-paper-research-design.md](../2026-10-14-paper-research-design.md)。分支：`feature/p5-papers`。代码根目录 `apps/api/mo_api/`。
> 对应：设计 §7.2 第 1 条、R6 第 ① 层。前置：P5-05。规模：S（1 个提交）。
> **纯函数，不联网，不调模型。**
> **测试规则：**CI 额度用完了，只在本地跑本任务 §6 的相关测试；全套只在阶段结束或合并前跑（设计 §12）。测试一律离线（respx / 假网关 / 假嵌入），不发起真实网络或付费调用。

## 1. 目标
新建 `services/papers/repo_citations.py`：输入 P4 的 `RepoSource`，输出仓库自己引用的论文种子（arXiv 号、DOI、bibtex 标题），带文件和行号，并标出哪些在"引用本项目"小节里（`primary`）。

## 2. 背景
- `RepoSource`（`services/mechanism/source.py`）：`files: dict[path, 全文]`，`line_of(path, offset)`。用 `load_source(task_id, plan_version, url)` 拿到。
- README 识别照 `services/mechanism/run.py` 的 `_readme_text`（文件名小写以 readme 开头）。
- 仓库导入时可能去掉了 docs（P4 超限裁剪），所以 docs 没有也是正常的。

## 3. 涉及文件
| 文件 | 改动 |
|---|---|
| `services/papers/__init__.py` | 新建（空） |
| `services/papers/repo_citations.py` | 新建 |
| `tests/unit/test_paper_repo_citations.py` | 新建 |

## 4. 步骤（提交 1）
```python
@dataclass(frozen=True)
class RepoCitation:
    ids: PaperIds | None          # 能识别出 id 时
    title: str | None             # bibtex/cff 里的标题（没有 id 时靠它搜）
    path: str
    line: int
    primary: bool                 # 位于引用小节 / CITATION.cff preferred-citation / bibtex 块
    raw: str                      # 命中的原文片段，≤160 字

CANDIDATE_FILES = 文件名小写匹配：readme*、citation.cff、*.bib、paper*.md、docs/**/*.{md,rst,txt}（docs 最多 30 个，按路径排序）
CITE_HEADINGS = re.compile(r"^\s{0,3}(#{1,6}|\.\.\s|=+|-+)?\s*(citation|citing|cite|reference|bibtex|引用|论文|paper)", re.I | re.M)

def extract_repo_citations(src: RepoSource, max_seeds: int = 12) -> list[RepoCitation]: ...
```
规则（每条都要有测试）：
1. **arXiv**：链接 `arxiv\.org/(abs|pdf|html)/([\w.\-/]+?)(v\d+)?(\.pdf)?\b` 直接认；裸号 `(?<![\d.])(\d{4}\.\d{4,5})(v\d+)?(?!\d)` 只有在前后 40 字符内出现 "arxiv"（不区分大小写）才认。用 `normalize_arxiv_id`。
2. **DOI**：`10\.\d{4,9}/[^\s"<>{}),\]]+`，去掉结尾 `.,;`；`10.48550/arxiv.<id>` 转成 arXiv 号。
3. **bibtex**：`@(article|inproceedings|misc|conference|techreport)\{` 开始的块（花括号配对到结束）里取 `title`、`eprint`、`doi`、`journal`/`booktitle`；块内的条目 `primary=True`。
4. **CITATION.cff**：`preferred-citation:` 小节下的 `doi:`、`title:`、`url:`（含 arxiv 时转 id）→ `primary=True`；`references:` 下的 → `primary=False`。不用 YAML 库，按缩进和正则读。
5. **primary**：bibtex/cff 规则之外，位于 `CITE_HEADINGS` 匹配的标题之后、下一个同级标题之前的命中也算 primary。
6. 忽略：徽章图片链接里的 DOI 如 zenodo 软件 DOI（`10.5281/zenodo.`）→ 跳过（这是软件归档不是论文）。
7. 去重：同一 `ids.key` 只留第一次出现，但若后面出现的是 primary 则升级为 primary。按 (primary 优先, 文件是 README 优先, 行号) 排序，截到 `max_seeds`。

## 5. 不要碰
不改 `services/mechanism/*`。

## 6. 测试（全部用内存里的 `RepoSource`）
- `test_arxiv_link_and_bare_id_with_context`；`test_bare_number_without_arxiv_context_ignored`（如版本号 `2023.1234` 附近没有 arxiv）。
- `test_doi_trailing_punct_and_datacite_arxiv`。
- `test_bibtex_block_primary`（hnswlib README 风格的 bibtex，含 `eprint={1603.09320}`）。
- `test_citation_cff_preferred_vs_references`。
- `test_cite_heading_section_marks_primary`。
- `test_zenodo_doi_skipped`。
- `test_dedupe_and_cap`。
- `test_line_numbers`：`line` 与 `src.line_of` 一致。

```bash
apps/api/.venv/bin/python -m pytest -q -p no:cacheprovider apps/api/mo_api/tests/unit/test_paper_repo_citations.py
```

## 7. 验收
- [ ] 测试通过；模块不 import httpx。

## 8. 回滚
删除新增文件。

## 9. Grok Build 提示词
```text
任务 P5-06：按 docs/maintenance/refactor-tasks/P5-06-repo-citation-extraction.md 实现 services/papers/repo_citations.py（arXiv/DOI/bibtex/CITATION.cff 抽取，标 primary，去重截断）和 §6 的测试。纯函数，不联网。提交 "P5-06: extract paper citations from repo files"。
```

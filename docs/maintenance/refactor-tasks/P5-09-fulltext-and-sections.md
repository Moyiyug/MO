# P5-09 全文读取与切节

> 设计：[../2026-10-14-paper-research-design.md](../2026-10-14-paper-research-design.md)。分支：`feature/p5-papers`。代码根目录 `apps/api/mo_api/`。
> 对应：设计 §7.6、R8。前置：P5-08。规模：M（2 个提交）。
> **测试规则：**CI 额度用完了，只在本地跑本任务 §6 的相关测试；全套只在阶段结束或合并前跑（设计 §12）。测试一律离线（respx / 假网关 / 假嵌入），不发起真实网络或付费调用。

## 1. 目标
1. `services/papers/fulltext.py`：把来源层下载的原始内容（arXiv HTML / PDF base64）变成按节切好的纯文本 `PaperText`；拿不到全文时退回摘要。
2. 新增依赖 `pypdf==5.1.0`。
3. `select_excerpts(text, budget)`：按设计 §7.6 的配额挑出喂给模型的片段。

## 2. 背景
- 下载在 `ArxivSource.fulltext`（P5-03）。非 arXiv 的开放获取 PDF（`record.pdf_url` / `oa_url` 以 .pdf 结尾或 content-type 是 pdf）在本任务里加一个 `fetch_oa_pdf(http, record)`。
- 结果按 `paper_key` 写进 `PaperRepository.upsert_record(..., fulltext_kind, fulltext)`（P5-05），下次直接读缓存。

## 3. 涉及文件
| 文件 | 改动 |
|---|---|
| `apps/api/requirements.txt`（以及 `constraints.txt` 如有对应约定） | 加 `pypdf==5.1.0`，带一行注释 "P5 论文全文兜底" |
| `services/papers/fulltext.py` | 新建 |
| `apps/api/mo_api/tests/fixtures/papers/arxiv_html_min.html`、`tiny.pdf` | 新建：手写最小 HTML（含 h2 节、math、table、参考文献节）；用 pypdf 生成一页含 "1 Introduction" / "4 Experiments" 文本的 PDF（生成脚本写在测试里，不要提交大文件，PDF < 20KB） |
| `tests/unit/test_paper_fulltext.py` | 新建 |

## 4. 步骤
### 提交 1：解析
```python
SECTION_KEYS = ("abstract", "introduction", "method", "experiments", "limitations", "other")
SECTION_PATTERNS = {   # 节标题 → key（大小写不敏感，允许前面有 "3" "3.1" "III." 之类编号）
  "introduction": r"introduction",
  "method": r"method|approach|algorithm|our model|proposed|framework",
  "experiments": r"experiment|evaluation|results|benchmark",
  "limitations": r"limitation|discussion|conclusion|future work",
}
DROP_SECTIONS = r"references|bibliography|acknowledg|appendix"

@dataclass
class PaperText:
    kind: FulltextKind
    sections: list[tuple[str, str, str]]     # (key, 原节标题, 文本)
    def joined(self) -> str: ...              # 用于引文核对（P5-11）

def parse_arxiv_html(html: str, *, max_chars: int) -> PaperText: ...   # html.parser 子类：按 h2/h3 切；跳过 math 的 alttext 以外内容（保留 alttext），figure caption 保留，table 单元格用 " | " 连接
def parse_pdf_base64(b64: str, *, max_chars: int) -> PaperText: ...    # pypdf 抽文本；去连字符断行 "lay-\nered"→"layered"；按 SECTION_PATTERNS 的行首标题切
def abstract_only(record: PaperRecord) -> PaperText: ...
```
- 遇到 `DROP_SECTIONS` 节之后的内容全部丢弃。总长截到 `max_chars`（`settings.paper_scout_fulltext_chars`）。
- pypdf 导入失败或解析抛错 → 返回 `abstract_only`，`logger.warning("PAPER_PDF_PARSE_FAILED key=...")`。

### 提交 2：获取 + 挑片段
```python
async def load_paper_text(reg, repo_cache, record, settings) -> PaperText:
    # 缓存有全文 → 直接解析缓存（缓存里存的是解析后的 joined 文本 + 节边界的 JSON；格式自定，写在模块 docstring）
    # 否则 arxiv 来源 fulltext() → 解析；否则 fetch_oa_pdf；否则 abstract_only；成功则写缓存
def select_excerpts(text: PaperText, budget: int) -> str:
    # 配额：abstract 全部；introduction 2500；method 3500；experiments 3000（优先含数字的段落）；limitations 1500；总 ≤ budget
    # 每段前加 "[节名]\n"，返回拼好的字符串
```

## 5. 不要碰
不改来源层的下载逻辑（只调用）。

## 6. 测试
- `test_html_sections_and_drop_references`、`test_html_keeps_table_cells`、`test_html_math_alttext`。
- `test_pdf_parse_sections`（测试内用 pypdf 现场生成 PDF 或读 tiny.pdf）、`test_pdf_dehyphenate`、`test_pdf_failure_falls_back_to_abstract`（monkeypatch pypdf 抛错）。
- `test_load_uses_cache_without_network`（假来源被调用即失败）、`test_load_writes_cache`。
- `test_select_excerpts_quota_and_numeric_priority`。

```bash
apps/api/.venv/bin/pip install pypdf==5.1.0
apps/api/.venv/bin/python -m pytest -q -p no:cacheprovider apps/api/mo_api/tests/unit/test_paper_fulltext.py
```

## 7. 验收
- [ ] 测试通过；没装 pypdf 时 `import services.papers.fulltext` 也不报错。

## 8. 回滚
撤销提交，删依赖行。

## 9. Grok Build 提示词
```text
任务 P5-09：按 docs/maintenance/refactor-tasks/P5-09-fulltext-and-sections.md 加 pypdf==5.1.0，实现 services/papers/fulltext.py（arXiv HTML/PDF 解析切节、缓存、按配额挑片段），两个提交，离线测试。pypdf 失败要退回摘要。提交 "P5-09 (n/2): ..."。
```

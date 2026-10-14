# P5-01 论文调研：数据模型与开关

> 设计：[../2026-10-14-paper-research-design.md](../2026-10-14-paper-research-design.md)。分支：`feature/p5-papers`（从合入 P4 之后的 master 新建）。代码根目录 `apps/api/mo_api/`。
> 对应：设计 §5、§6。前置：P4 已合入 master。规模：S（1 个提交）。
> **只新增模型和配置，不接入流水线，不联网，不调用模型。**
> **测试规则：**CI 额度用完了，只在本地跑本任务 §6 的相关测试；全套只在阶段结束或合并前跑（设计 §12）。测试一律离线（respx / 假网关 / 假嵌入），不发起真实网络或付费调用。

## 1. 目标
1. 新建 `models/paper.py`，内容按设计 §5 原样实现（字段名、类型、长度上限一字不改）。
2. 在 `config.py` 的 `Settings` 里，紧跟 `mechanism_export_mermaid` 之后，加入设计 §6 的全部 `paper_scout_*` 字段和 `semantic_scholar_api_key`。
3. 在仓库根目录的 `.env.example`（没有就找 `apps/api/.env.example`，用 `rg --files -g '*.env.example'`）末尾加设计 §6.1 的四个变量，值留空，每个一行中文注释写明“可选，不填用匿名额度”。
4. `ReportSnapshot`（`models/report_v3.py`，`mechanism_figures` 那一行之后）加 `papers: PaperScoutResult | None = None`。

## 2. 背景
- 写法照 `models/mechanism.py`（P4-01）：`from __future__ import annotations`、pydantic v2、`Field(max_length=...)`、`Literal`。
- 设置项写法照 `mechanism_*`（`config.py` 约 178 行）：`Field(default=..., ge=..., le=...)`。
- `semantic_scholar_api_key`：如果 `Settings` 里已有类似 `SecretStr` 的写法就照用；不要把它加进任何会序列化给前端或日志的列表（`rg -n "paper_index_dir" config.py` 能看到有一个字段白名单列表，**不要**把新 key 加进去）。

## 3. 涉及文件
| 文件 | 改动 |
|---|---|
| `models/paper.py` | 新建 |
| `config.py` | 加字段 |
| `models/report_v3.py` | 加 `papers` 字段 |
| `.env.example` | 加 §6.1 的可选变量（值留空） |
| `tests/unit/test_paper_models.py` | 新建 |

## 4. 步骤（提交 1）
```python
# models/paper.py 关键部分（其余字段见设计 §5）
SCHEMA_VERSION = "paper-scout-v1"
CARD_VERSION = "paper-card-v1"

_ARXIV_VER = re.compile(r"v\d+$")

def normalize_arxiv_id(raw: str | None) -> str | None:
    """'arXiv:1603.09320v4' / 'https://arxiv.org/abs/1603.09320v2' -> '1603.09320'；不认识返回 None。"""

def normalize_doi(raw: str | None) -> str | None:
    """去 'https://doi.org/'、'doi:' 前缀，转小写，去结尾的 .,;)]；不以 '10.' 开头返回 None。"""

def normalize_title(title: str) -> str:
    """小写、去标点、合并空白，用于去重。"""

class PaperIds(BaseModel):
    arxiv_id: str | None = None
    doi: str | None = None
    openalex_id: str | None = None
    s2_id: str | None = None
    @model_validator(mode="after")   # 规范化 arxiv_id/doi；四个全空时报错
    @property
    def key(self) -> str: ...        # "arxiv:1603.09320" > "doi:10.1109/..." > "openalex:W..." > "s2:..."
```
- `PaperCard.url`：有 arxiv_id 用 `https://arxiv.org/abs/<id>`，否则 `https://doi.org/<doi>`，否则 OpenAlex 页面。写一个 `paper_url(ids) -> str` 帮助函数。
- `PaperScoutResult.source_status` 用 `dict[str, Literal[...]]`（key 用字符串，便于 P5-18 加镜像名）。

## 5. 不要碰
不改 `models/mechanism.py`；不改现有 `paper_research` 节点。

## 6. 测试（`tests/unit/test_paper_models.py`）
- `test_normalize_arxiv_id`：`"arXiv:1603.09320v4"`、`"https://arxiv.org/pdf/1603.09320v2.pdf"`、`"cs/0112017"`、`"hello"` → `1603.09320`、`1603.09320`、`cs/0112017`、None。
- `test_normalize_doi`：`"https://doi.org/10.1109/TPAMI.2018.2889473."` → `10.1109/tpami.2018.2889473`。
- `test_paper_ids_key_priority` 和 `test_paper_ids_all_empty_rejected`。
- `test_card_field_lengths`：超长 `text` 抛 ValidationError。
- `test_settings_defaults`：`Settings().paper_scout is False`，`paper_scout_max_calls == 9`，`semantic_scholar_api_key == ""` 且 `openalex_api_key == ""`（不填 key 是正常默认）。
- `test_snapshot_papers_optional`：旧快照 JSON（没有 papers 字段）能正常 `model_validate`。

```bash
apps/api/.venv/bin/python -m pytest -q -p no:cacheprovider apps/api/mo_api/tests/unit/test_paper_models.py apps/api/mo_api/tests/unit/test_mechanism_models.py
```

## 7. 验收
- [ ] 上述测试通过；`models/paper.py` 不 import 任何网络库。

## 8. 回滚
删新文件，撤销 `config.py`、`report_v3.py` 的改动。

## 9. Grok Build 提示词
```text
任务 P5-01：按 docs/maintenance/refactor-tasks/P5-01-paper-models-and-settings.md 实现 models/paper.py（字段照设计 §5）、config.py 的 paper_scout_* 设置、ReportSnapshot.papers 字段，并写 §6 的测试。只跑 §6 的测试。提交 "P5-01: paper models and settings"。
```

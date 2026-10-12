# P4-02 机制解读：读取源码快照与行号工具（纯函数）

> 对应：设计 §2（快照、切块）、§7.7。前置：P4-01。规模：S（1 个提交）。
> **只新增模块，不接入流水线，不调用模型。**

## 1. 目标
新建 `services/mechanism/source.py`，提供以下内容：
1. 从 `(task_id, plan_version, canonical_url)` 取到 `RepoSource`，包括文件全文和每个文件的行偏移表；
2. 把字符偏移换算成行号；
3. 把向量命中 `RepoHit` 换算成 `CodeLocation`；
4. 校验一个 `CodeLocation` 是否真实存在；
5. 截取带行号前缀的代码摘录。

## 2. 背景
- 快照读取：`RepoSnapshotStore(get_settings().chroma_index_dir).load(task_id, snapshot_ref) -> RepoDigest`。用法见 `workflows/nodes/repo_ingest.py` 中的 `_completed_handle`。
- 记录查询：`RepoIngestRepository(db.get_engine()).list_by_task(task_id)`，每行带有 `plan_version`、`canonical_source_uri`、`snapshot_ref`、`published_collection`。用法见 `workflows/nodes/code_understanding.py` 中的 `_published_urls`。
- 切块：`storage/repo_chunking.py`，按 1500 字符窗口切，重叠 200。`RepoHit.document` 是原文的一个子串，`locator` 是文件路径。

## 3. 涉及文件
| 文件 | 改动 |
|---|---|
| `apps/api/mo_api/services/mechanism/__init__.py` | 新建（空） |
| `apps/api/mo_api/services/mechanism/source.py` | 新建 |
| `apps/api/mo_api/tests/unit/test_mechanism_source.py` | 新建 |

## 4. 步骤（提交 1）
接口（签名照抄，实现自写）：

```python
from __future__ import annotations
from bisect import bisect_right
from dataclasses import dataclass, field
from ...models.mechanism import CodeLocation, Language
from ...models.repo import RepoDigest
from ...models.repo_ingest import RepoHit

EXT_LANG: dict[str, Language] = {".py": "python", ".pyx": "python", ".pyi": "python",
    ".h": "cpp", ".hpp": "cpp", ".hh": "cpp", ".cc": "cpp", ".cpp": "cpp", ".cxx": "cpp", ".c": "c"}

def language_of(path: str) -> Language: ...          # 按扩展名；.h 视为 cpp

@dataclass
class RepoSource:
    source_uri: str
    snapshot_ref: str | None
    files: dict[str, str]                             # path -> 全文（来自 RepoDigest.content）
    tree: str = ""
    _line_starts: dict[str, list[int]] = field(default_factory=dict, repr=False)

    def line_starts(self, path: str) -> list[int]: ...    # 懒计算，[0, 第2行起始偏移, ...]
    def line_of(self, path: str, offset: int) -> int: ... # 1-based；bisect_right(starts, offset)
    def line_count(self, path: str) -> int: ...
    def lines(self, path: str, start: int, end: int) -> list[str]: ...  # 1-based 闭区间，越界截断

def from_digest(digest: RepoDigest, snapshot_ref: str | None) -> RepoSource: ...

def load_source(task_id: str, plan_version: int | None, canonical_url: str) -> RepoSource | None:
    """读记录 → snapshot_ref → 快照。任何一步缺失返回 None（调用方记 skipped），不抛错。"""

def hit_to_location(src: RepoSource, hit: RepoHit) -> CodeLocation | None:
    """hit.document 在 src.files[hit.locator] 中 find；找不到用前 200 字符再 find；仍找不到 None。"""

def verify_location(src: RepoSource, loc: CodeLocation, *, symbol_required: bool = False) -> bool:
    """文件存在、行号不越界；symbol_required 时 loc.symbol 的最后一段（按 :: 或 . 切）出现在该行区间内。"""

def excerpt(src: RepoSource, loc: CodeLocation, max_chars: int) -> str:
    """每行前缀 'L{n}: '；超过 max_chars 时保留开头 70% + '  …（中间省略 k 行）…' + 结尾 30%。"""
```

规则：
- `load_source` 只选 `plan_version` 相同、`canonical_source_uri == canonical_url` 且 `snapshot_ref` 非空的那条记录。`plan_version` 为 None 时取最大的版本。
- 读快照时如果抛出 `RepoSnapshotError`，返回 None，并用 `logger.warning("MECHANISM_SNAPSHOT_MISSING ...")` 记一条日志。**不要打印文件内容。**

## 5. 不要碰
不改 `repo_snapshot_store.py`、`repo_chunking.py`、`vector_store.py`。

## 6. 测试（`test_mechanism_source.py`，全部用内存中的 `RepoDigest`，不碰数据库）
- `test_line_of_and_lines`：3 行文本，检查偏移 0、第 2 行首字符、末尾三个位置的行号，以及越界截断。
- `test_hit_to_location_maps_window`：在一个 3000 字符的文件里，取 `chunk_text` 的第 2 个窗口作为 `RepoHit.document`，换算出的起止行号应与手工计算一致。
- `test_hit_to_location_missing_returns_none`
- `test_verify_location_symbol`：`symbol="HierarchicalNSW::addPoint"` 所在区间内含 `addPoint` 时为 True，不含时为 False，文件不存在时也为 False。
- `test_excerpt_truncates_with_marker`
- `test_load_source_missing_record_returns_none`：用 monkeypatch 把 `RepoIngestRepository.list_by_task` 替换成返回 `[]`。

```bash
apps/api/.venv/bin/python -m pytest -q -p no:cacheprovider apps/api/mo_api/tests/unit/test_mechanism_source.py
```

## 7. 验收
- [ ] 6 个用例通过；模块里没有任何网络或模型调用。

## 8. 回滚
删除新增的文件。

## 9. Grok Build 提示词
```text
你在仓库 MO 的 feature/p4-mechanism 分支。任务 P4-02：机制解读的源码快照读取与行号工具。按 docs/maintenance/refactor-tasks/P4-02-source-snapshot-and-locations.md §4 的签名实现 services/mechanism/source.py，§6 写 6 个测试。
只新增文件；不改快照/切块/向量模块；不打印源码内容。测试全绿后提交 "P4-02: mechanism source snapshot and line locations"。
```

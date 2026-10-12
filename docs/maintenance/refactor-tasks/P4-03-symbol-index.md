# P4-03 机制解读：符号索引（Python ast + tree-sitter C/C++）

> 对应：设计 §3（依赖取舍）、§7.1。前置：P4-02。规模：M（2 个提交：1 依赖与 Python，2 C/C++）。
> **不调用模型，不联网。**

## 1. 目标
新建 `services/mechanism/symbols.py`，对 `RepoSource` 产出 `SymbolIndex`，内容是定义、引用（调用）和每个文件的统计。

## 2. 背景与依赖
- 新增依赖，写进 `apps/api/requirements.txt` 的"工具"段，用精确版本：
  ```
  tree-sitter==0.26.0
  tree-sitter-python==0.25.0   # 只作备用；Python 主路径用标准库 ast
  tree-sitter-cpp==0.23.4
  tree-sitter-c==0.24.2
  ```
  这几个都是自带二进制的 wheel，**离线可用**。不要使用 `tree-sitter-language-pack`，它会在运行时联网下载语法文件。
- `apps/api/constraints.txt` 也要同步锁定版本，按文件头注释的方法生成：`uv pip install ... && uv pip freeze`，只追加这 4 行。
- 用法（已在 Python 3.13 上实测）：
  ```python
  import tree_sitter as ts, tree_sitter_cpp
  parser = ts.Parser(ts.Language(tree_sitter_cpp.language()))
  tree = parser.parse(source_bytes)
  ```

## 3. 涉及文件
| 文件 | 改动 |
|---|---|
| `apps/api/requirements.txt`、`apps/api/constraints.txt` | 加 4 个依赖（提交 1） |
| `apps/api/mo_api/services/mechanism/symbols.py` | 新建 |
| `apps/api/mo_api/tests/unit/test_mechanism_symbols.py` | 新建 |

## 4. 步骤

```python
@dataclass(frozen=True)
class Definition:
    name: str            # 末段名，例如 addPoint
    qualname: str        # 例如 HierarchicalNSW::addPoint / lightgbm.basic.Booster.update
    kind: Literal["function", "method", "class"]
    path: str
    start_line: int
    end_line: int
    signature: str       # 一行，≤160 字符，例如 "void addPoint(const void* data_point, labeltype label, int level = -1)"
    language: Language

@dataclass(frozen=True)
class Reference:
    name: str            # 被调用的末段名
    path: str
    line: int
    enclosing: str | None  # 所在定义的 qualname
    receiver: str | None   # a.b() 里的 a；_LIB.X() 里的 _LIB

@dataclass
class SymbolIndex:
    definitions: list[Definition]
    references: list[Reference]
    by_name: dict[str, list[Definition]]
    skipped: dict[str, str]          # path -> reason（filtered / too_large / parse_failed）
    def defs_in(self, path: str) -> list[Definition]: ...
    def calls_from(self, qualname: str) -> list[Reference]: ...
    def enclosing_def(self, path: str, line: int) -> Definition | None: ...   # 最内层

SKIP_DIR_PARTS = ("test", "tests", "testing", "benchmark", "benchmarks", "bench", "examples", "example",
                  "third_party", "thirdparty", "contrib", "external", "vendor", "gpu", "cuda", "docs", "doc")
MAX_FILE_BYTES = 400_000

def is_trace_candidate(path: str) -> bool: ...   # 源码扩展名，且路径各段都不在 SKIP_DIR_PARTS，不以 test_ 开头，不是 *.cu
def build_symbol_index(src: RepoSource, *, paths: Iterable[str] | None = None) -> SymbolIndex: ...
```

### 提交 1：依赖 + Python
- Python 用 `ast.parse`，遍历 `FunctionDef/AsyncFunctionDef/ClassDef`。
  - `qualname` 写成 `模块点路径.类.方法`。模块路径由文件路径去掉 `.py`，把 `/` 换成 `.` 得到。
  - `ast.Call` 中，`func` 为 `Name` 时取 `id`；为 `Attribute` 时取 `attr`，`receiver` 取 `ast.unparse(func.value)`，最长 40 字符。
- 遇到 `SyntaxError`，`skipped[path]="parse_failed"`。

### 提交 2：C/C++
- tree-sitter 节点类型：
  - `function_definition`：名字取 `declarator` 链上的 `function_declarator` → `declarator`，可能是 `identifier`、`field_identifier`、`qualified_identifier` 或 `destructor_name`。
  - 类：`class_specifier`、`struct_specifier`，记录它们的 `name`，并让类体内的方法 `qualname` 加上 `Class::` 前缀。
  - 模板：`template_declaration` 只是外层包裹，继续向内递归即可。
  - 调用：`call_expression` 的 `function` 字段是 `identifier` 时直接取名字；是 `field_expression` 时取 `field`，`receiver` 取 `argument` 的文本；是 `qualified_identifier` 时取最后一段。
- `signature`：取函数体 `{` 之前的源码文本，把连续空白压缩成一个空格。
- 错误比例：`root.has_error` 为真，且 ERROR 节点覆盖的字节数超过 30% 时，记 `parse_failed`。
- 导入 tree_sitter 失败时，退回正则：
  - 用 `^\s*[\w:<>\*&\s]+?\b(\w+)\s*\([^;]*\)\s*(const)?\s*\{` 抽取定义；
  - 用 `\b(\w+)\s*\(` 抽取调用；
  - 定义的 `end_line` 用花括号配对来估算；
  - 所有结果都标记 `regex_fallback`（在 `skipped` 里记 `regex_fallback`，不跳过）。

## 5. 不要碰
不改向量库、不改快照；不引入 networkx 或 tree-sitter-language-pack。

## 6. 测试（内联字符串当作仓库内容）
- `test_python_defs_and_calls`：类方法 qualname、`self.foo()` 的 `receiver="self"`、嵌套函数。
- `test_cpp_class_method_and_template`：`template<typename T> class HierarchicalNSW { void addPoint(...) { searchBaseLayer(...); } };` 能抽出 `HierarchicalNSW::addPoint`，并识别出它对 `searchBaseLayer` 的调用。
- `test_cpp_out_of_class_definition`：`void GBDT::TrainOneIter(...) {...}` 的 qualname 为 `GBDT::TrainOneIter`。
- `test_skip_filters`：`tests/x.py`、`benchmarks/a.cpp`、`faiss/gpu/x.cu` 都会被过滤。
- `test_enclosing_def_innermost`
- `test_regex_fallback_when_tree_sitter_missing`：用 monkeypatch 让 `symbols._load_cpp_parser` 返回 None。

```bash
apps/api/.venv/bin/python -m pip install -r apps/api/requirements.txt -c apps/api/constraints.txt   # 或 uv pip install 同参数
apps/api/.venv/bin/python -m pytest -q -p no:cacheprovider apps/api/mo_api/tests/unit/test_mechanism_symbols.py
```

## 7. 验收
- [ ] 6 个用例通过；`requirements.txt` 和 `constraints.txt` 都已更新，CI 的 backend-fast 安装成功。
- [ ] 断网状态下（`HTTPS_PROXY=http://127.0.0.1:9`）测试仍然通过。

## 8. 回滚
撤回依赖改动，删除新增的文件。

## 9. Grok Build 提示词
```text
你在仓库 MO 的 feature/p4-mechanism 分支。任务 P4-03：机制解读的符号索引。读 docs/maintenance/refactor-tasks/P4-03-symbol-index.md。
第 1 步：加 4 个 tree-sitter 依赖（requirements.txt + constraints.txt，精确版本），实现 services/mechanism/symbols.py 的数据类与 Python(ast) 部分和对应测试，提交 "P4-03 (1): ..."。
第 2 步：实现 C/C++ tree-sitter 抽取与正则回退，补齐测试，提交 "P4-03 (2): ..."。
不要用 tree-sitter-language-pack（运行时联网）；不调用模型；只改 §3 列出的文件。
```

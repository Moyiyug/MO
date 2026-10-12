# P4-06 机制解读：跨语言绑定桥（pybind11 / SWIG / ctypes）

> 对应：设计 §7.4、决定 W4。前置：P4-05。规模：M（1 个提交）。**不调用模型。**

## 1. 目标
新建 `services/mechanism/bridge.py`，给出两样东西：
- 仓库的 `BindingKind`；
- 对 Python 层的一个名字，找出它在原生层对应的候选 `Definition`。

## 2. 背景
真实仓库的预期结构见设计 §7.4 的表格。测试一律使用 P4-05 的夹具仓库。

## 3. 涉及文件
| 文件 | 改动 |
|---|---|
| `apps/api/mo_api/services/mechanism/bridge.py` | 新建 |
| `apps/api/mo_api/tests/unit/test_mechanism_bridge.py` | 新建 |

## 4. 步骤
```python
PYBIND_DEF = re.compile(r'\.def\(\s*"(\w+)"\s*,\s*&([\w:<>, ]+?)::(\w+)')
PYBIND_ARG = re.compile(r'py::arg\(\s*"(\w+)"\s*\)')
CTYPES_CALL = re.compile(r'\b_?LIB\.(\w+)\s*\(')
SWIG_INCLUDE = re.compile(r'^%include\s+"([^"]+)"', re.M)

@dataclass(frozen=True)
class BridgeHit:
    py_name: str
    native: list[Definition]          # 候选，按优先级
    kind: BindingKind
    confirmed: bool                   # 恰好 1 个候选且来自显式映射（pybind .def / ctypes 同名函数）
    binding_location: CodeLocation | None
    py_args: tuple[str, ...] = ()     # pybind 的 py::arg 名，作为参数候选

def detect_binding(src: RepoSource) -> BindingKind:
    """有 PYBIND11_MODULE → pybind11；有 *.swig/*.i 且含 %module → swig；
    .py 中匹配 CTYPES_CALL 且同名 C 函数存在 → ctypes；有 .pyx → cython；只有 .py → pure_python；否则 unknown。"""

def bridge(py_def: Definition, src: RepoSource, index: SymbolIndex, kind: BindingKind) -> BridgeHit | None:
    """pybind11：在绑定文件找 .def("py_name", &Cls::cpp)；返回 cpp 的定义（Cls::cpp 或任意 ::cpp）。
         再往下：若 cpp 方法体里只是转调另一个对象的同类方法（如 addItems→appr_alg->addPoint），
         把被调方加入候选，confirmed 只在唯一时为 True。py_args 取该 .def 那一行到下一个 .def 之间的 py::arg。
       swig：在 %include 的头文件里找与 py_name 同名的方法；同名多于 1 个（虚函数/覆盖）→ 全部列为候选，confirmed=False。
       ctypes：py_def 方法体里的 _LIB.X( → index.by_name["X"]（C 函数）；再取 X 方法体内首个 `->Y(`/`.Y(` 调用的 Y 定义为下一候选。
       pure_python / cython：返回 None（调用方直接在 Python 内追踪）。"""
```

## 5. 不要碰
只新增文件。

## 6. 测试
- `test_detect_binding_kinds`：三个夹具分别得到 pybind11、swig、ctypes，纯 Python 的小夹具得到 pure_python。
- `test_pybind_maps_add_items_to_addPoint`：候选里包含 `addPoint`，`py_args` 非空（夹具里写了 `py::arg("data")`）。
- `test_swig_virtual_gives_multiple_unconfirmed`：`add` 的候选包含 `IndexFlat::add` 和 `IndexIVF::add`，`confirmed=False`。
- `test_ctypes_maps_to_c_api_then_gbdt`：候选依次为 `LGBM_BoosterUpdateOneIter`、`GBDT::TrainOneIter`。

```bash
apps/api/.venv/bin/python -m pytest -q -p no:cacheprovider apps/api/mo_api/tests/unit/test_mechanism_bridge.py
```

## 7. 验收
- [ ] 4 个用例通过。

## 8. 回滚
删除新增的文件。

## 9. Grok Build 提示词
```text
你在仓库 MO 的 feature/p4-mechanism 分支。任务 P4-06：跨语言绑定桥。按 docs/maintenance/refactor-tasks/P4-06-binding-bridge.md §4 实现 services/mechanism/bridge.py，用 P4-05 的夹具写 §6 的 4 个测试，全绿后提交 "P4-06: mechanism binding bridge"。不调用模型，只新增文件。
```

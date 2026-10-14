"""Map a Python entry onto native definitions. No model calls."""
from __future__ import annotations

import re
from dataclasses import dataclass

from ...models.mechanism import BindingKind, CodeLocation
from .source import RepoSource, language_of
from .symbols import Definition, SymbolIndex

PYBIND_DEF = re.compile(r'\.def\(\s*"(\w+)"\s*,\s*&([\w:<>, ]+?)::(\w+)')
PYBIND_ARG = re.compile(r'py::arg\(\s*"(\w+)"\s*\)')
CTYPES_CALL = re.compile(r"\b_?LIB\.(\w+)\s*\(")
CPY_METHOD = re.compile(r'\{\s*"(\w+)"\s*,\s*(?:\(\s*PyCFunction\s*\)\s*)?(\w+)\s*,\s*METH_')
_NON_PY_SWIG = ("go", "lua", "java", "csharp", "ruby", "r_")
SWIG_INCLUDE = re.compile(r'^%include\s+"([^"]+)"', re.M)
_FORWARD_CALL = re.compile(r"(?:->|\.)(\w+)\s*\(")


@dataclass(frozen=True)
class BridgeHit:
    py_name: str
    native: list[Definition]
    kind: BindingKind
    confirmed: bool
    binding_location: CodeLocation | None
    py_args: tuple[str, ...] = ()


def detect_binding(src: RepoSource) -> BindingKind:
    """Classify the repo from binding markers. Order follows the design table."""
    texts = list(src.files.items())
    if any("PYBIND11_MODULE" in text or "PYBIND11_PLUGIN" in text for _path, text in texts):
        return "pybind11"
    names = set()
    for path, text in texts:
        if path.endswith(".py"):
            names.update(CTYPES_CALL.findall(text))
    ctypes_ok = bool(names) and any(
        name in {item.name for item in _c_definitions(src, names)} for name in names
    )
    swig_any = False
    for path, text in texts:
        lowered = path.replace("\\", "/").lower()
        if (lowered.endswith(".swig") or lowered.endswith(".i")) and "%module" in text:
            # A SWIG file for another language (annoygomodule.i) is not the Python binding.
            stem = lowered.rsplit("/", 1)[-1]
            if any(tag in stem for tag in _NON_PY_SWIG) and "python" not in stem:
                continue
            if "python" in text.lower() or not ctypes_ok:
                return "swig"
            # LightGBM ships a Java SWIG module next to its ctypes Python package.
            swig_any = True
    for path, text in texts:
        if language_of(path) in {"c", "cpp"} and "PyMethodDef" in text and CPY_METHOD.search(text):
            return "cpython"
    if ctypes_ok:
        return "ctypes"
    if swig_any:
        return "swig"
    if any(path.endswith(".pyx") for path, _text in texts):
        return "cython"
    if any(path.endswith(".py") for path, _text in texts) and not any(
        language_of(path) in {"c", "cpp"} for path in src.files
    ):
        return "pure_python"
    return "unknown"


def _c_definitions(src: RepoSource, names: set[str]) -> list[Definition]:
    """Used only by detect_binding before an index exists. Scans function headers."""
    found: list[Definition] = []
    pattern = re.compile(r"\b(" + "|".join(re.escape(name) for name in names) + r")\s*\(")
    for path, text in src.files.items():
        if language_of(path) not in {"c", "cpp"}:
            continue
        for match in pattern.finditer(text):
            line = text.count("\n", 0, match.start()) + 1
            found.append(
                Definition(
                    name=match.group(1),
                    qualname=match.group(1),
                    kind="function",
                    path=path,
                    start_line=line,
                    end_line=line,
                    signature=match.group(1),
                    language=language_of(path),
                )
            )
    return found


def _location(path: str, text: str, offset: int) -> CodeLocation:
    from .source import statement_end_line

    line = text.count("\n", 0, offset) + 1
    end = max(line, statement_end_line(text, offset))
    return CodeLocation(path=path, start_line=line, end_line=end, language=language_of(path))


def _defs_named(index: SymbolIndex, name: str, *, qual_suffix: str | None = None) -> list[Definition]:
    found = list(index.by_name.get(name, []))
    if qual_suffix is None:
        return found
    exact = [item for item in found if item.qualname == qual_suffix or item.qualname.endswith("::" + name)]
    return exact or found


def _body(src: RepoSource, item: Definition) -> str:
    rows = src.files.get(item.path, "").splitlines()
    if not rows:
        return ""
    return "\n".join(rows[item.start_line - 1 : item.end_line])


def bridge(
    py_def: Definition, src: RepoSource, index: SymbolIndex, kind: BindingKind
) -> BridgeHit | None:
    if kind in {"pure_python", "cython"}:
        return None
    if kind == "pybind11":
        return _bridge_pybind(py_def, src, index)
    if kind == "swig":
        return _bridge_swig(py_def, src, index)
    if kind == "ctypes":
        return _bridge_ctypes(py_def, src, index)
    if kind == "cpython":
        return _bridge_cpython(py_def, src, index)
    return None


def _bridge_cpython(py_def: Definition, src: RepoSource, index: SymbolIndex) -> BridgeHit | None:
    """CPython C-API method table: {"add_item", (PyCFunction)py_an_add_item, METH_...}.

    Only the C wrapper is returned; the call walk then reaches the C++ method it calls."""
    for path, text in src.files.items():
        if language_of(path) not in {"c", "cpp"} or "PyMethodDef" not in text:
            continue
        for match in CPY_METHOD.finditer(text):
            if match.group(1) != py_def.name:
                continue
            wrappers = [item for item in index.by_name.get(match.group(2), []) if item.path == path]
            wrappers = wrappers or list(index.by_name.get(match.group(2), []))
            return BridgeHit(
                py_name=py_def.name,
                native=wrappers[:1],
                kind="cpython",
                confirmed=bool(wrappers),
                binding_location=_location(path, text, match.start()),
            )
    return None


def _bridge_pybind(py_def: Definition, src: RepoSource, index: SymbolIndex) -> BridgeHit | None:
    for path, text in src.files.items():
        for match in PYBIND_DEF.finditer(text):
            if match.group(1) != py_def.name:
                continue
            cpp_name = match.group(3)
            owner = match.group(2).split("<", 1)[0].strip()
            named = index.by_name.get(cpp_name, [])
            # The owner class in the .def line decides; the suffix match is only a fallback
            # (hnswlib binds Index::addItems and BFIndex::addItems under one name).
            native = [item for item in named if item.qualname == f"{owner}::{cpp_name}"] or [
                item for item in named if item.qualname.endswith(f"::{cpp_name}")
            ]
            forwarded = _forwarded(native, src, index)
            ordered = native + [item for item in forwarded if item not in native]
            window_end = text.find('.def("', match.end())
            if window_end < 0:
                window_end = len(text)
            args = tuple(PYBIND_ARG.findall(text[match.start() : window_end]))
            confirmed = len(ordered) == 1
            return BridgeHit(
                py_name=py_def.name,
                native=ordered,
                kind="pybind11",
                confirmed=confirmed,
                binding_location=_location(path, text, match.start()),
                py_args=args,
            )
    return None


def _forwarded(native: list[Definition], src: RepoSource, index: SymbolIndex) -> list[Definition]:
    extra: list[Definition] = []
    for item in native:
        calls = _FORWARD_CALL.findall(_body(src, item))
        unique = []
        for name in calls:
            if name not in unique:
                unique.append(name)
        if len(unique) != 1:
            continue
        for candidate in index.by_name.get(unique[0], []):
            if candidate not in extra and candidate not in native:
                extra.append(candidate)
    return extra


def _bridge_swig(py_def: Definition, src: RepoSource, index: SymbolIndex) -> BridgeHit | None:
    includes: list[str] = []
    binding_path = None
    binding_at = 0
    for path, text in src.files.items():
        lowered = path.replace("\\", "/").lower()
        if lowered.endswith(".swig") or lowered.endswith(".i"):
            found = SWIG_INCLUDE.findall(text)
            if found:
                includes.extend(found)
                binding_path = path
                binding_at = text.find("%include")
    if not includes:
        return None
    included = {item.replace("\\", "/") for item in includes}
    native = [
        item
        for item in index.by_name.get(py_def.name, [])
        if item.path.replace("\\", "/") in included or any(
            item.path.replace("\\", "/").endswith(header) for header in included
        ) or any(item.qualname.endswith(f"::{py_def.name}") for _header in included)
    ]
    # Prefer implementations whose qualname ends with the method, including overrides
    # that live outside the included header.
    if not any(item.kind == "method" for item in native):
        native = [
            item
            for item in index.definitions
            if item.name == py_def.name and "::" in item.qualname
        ]
    else:
        overrides = [
            item
            for item in index.definitions
            if item.name == py_def.name and "::" in item.qualname and item not in native
        ]
        native = native + overrides
    location = None
    if binding_path is not None:
        location = _location(binding_path, src.files[binding_path], max(binding_at, 0))
    return BridgeHit(
        py_name=py_def.name,
        native=native,
        kind="swig",
        confirmed=False if len(native) != 1 else True,
        binding_location=location,
    )


def _bridge_ctypes(py_def: Definition, src: RepoSource, index: SymbolIndex) -> BridgeHit | None:
    body = _body(src, py_def)
    match = CTYPES_CALL.search(body)
    if match is None:
        return None
    c_name = match.group(1)
    native = list(index.by_name.get(c_name, []))
    forwarded: list[Definition] = []
    for item in native:
        calls = _FORWARD_CALL.findall(_body(src, item))
        if not calls:
            continue
        for candidate in index.by_name.get(calls[0], []):
            if candidate not in native and candidate not in forwarded:
                forwarded.append(candidate)
    return BridgeHit(
        py_name=py_def.name,
        native=native + forwarded,
        kind="ctypes",
        confirmed=len(native) == 1 and not forwarded,
        binding_location=CodeLocation(
            path=py_def.path,
            start_line=py_def.start_line,
            end_line=py_def.start_line,
            symbol=c_name,
            language="python",
        ),
    )

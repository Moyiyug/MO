from pathlib import Path

import pytest

from mo_api.repro.test_validation import propose_tests


pytestmark = pytest.mark.pure_unit


def _write(root: Path, name: str, contents: str) -> None:
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(contents, encoding="utf-8")


def test_selects_only_one_small_asserted_pytest_file_without_importing_it(tmp_path):
    _write(tmp_path, "tests/test_large.py", "def test_a():\n    assert 1\ndef test_b():\n    assert 2\n")
    _write(tmp_path, "tests/test_small.py", "raise RuntimeError('must not import')\ndef test_value():\n    assert 2 + 2 == 4\n")

    proposal, target = propose_tests(tmp_path, ".")

    assert proposal["status"] == "proposed"
    assert target["argv"] == ["python", "-m", "pytest", "tests/test_small.py", "-q", "--color=no", "-o", "addopts="]
    assert target["kind"] == "test_suite"
    assert target["test_framework"] == "pytest"
    assert target["cwd"] == "."
    assert target["source_ref"] == "tests/test_small.py"
    assert target["source_files"] == ["tests/test_small.py"]
    assert "tests/test_small.py" in target["description"]
    assert "仅" in target["description"]
    assert "stdout_regex" not in target
    assert any("至少" in line for line in proposal["expected_output"])
    assert any("pytest" in line for line in proposal["inputs"])


@pytest.mark.parametrize("name", ["test_math.py", "math_test.py", "test/test_math.py", "tests/unit/test_math.py"])
def test_finds_common_test_locations(name, tmp_path):
    _write(tmp_path, name, "def test_sum():\n    assert 1 + 1 == 2\n")

    proposal, target = propose_tests(tmp_path, ".")

    assert proposal["status"] == "proposed"
    assert target["source_ref"] == name


@pytest.mark.parametrize("base", ["package", "src/package"])
def test_finds_package_contained_tests(base, tmp_path):
    _write(tmp_path, f"{base}/__init__.py", "")
    _write(tmp_path, f"{base}/tests/test_math.py", "def test_sum():\n    assert 1 + 1 == 2\n")

    proposal, target = propose_tests(tmp_path, ".")

    assert proposal["status"] == "proposed"
    assert target["source_ref"] == f"{base}/tests/test_math.py"


@pytest.mark.parametrize("base_import,base", [
    ("import unittest", "unittest.TestCase"),
    ("import unittest as ut", "ut.TestCase"),
    ("from unittest import TestCase as Case", "Case"),
])
def test_uses_stdlib_unittest_for_real_testcase(base_import, base, tmp_path):
    _write(tmp_path, "tests/test_math.py", f"{base_import}\nclass MathChecks({base}):\n    def test_sum(self):\n        self.assertEqual(1 + 1, 2)\n")

    proposal, target = propose_tests(tmp_path, ".")

    assert proposal["status"] == "proposed"
    assert target["test_framework"] == "unittest"
    assert target["argv"] == ["python", "-m", "unittest", "tests/test_math.py"]
    assert not any("pytest" in item for item in proposal["inputs"])


def test_mixed_pytest_and_unittest_file_uses_pytest(tmp_path):
    _write(tmp_path, "test_math.py", "import unittest\nclass Checks(unittest.TestCase):\n    def test_sum(self):\n        self.assertEqual(2, 2)\ndef test_other():\n    assert 3 == 3\n")

    _, target = propose_tests(tmp_path, ".")

    assert target["test_framework"] == "pytest"


@pytest.mark.parametrize("imports,assertion", [
    ("from numpy.testing import assert_allclose as close", "close([2], [2])"),
    ("import numpy as np", "np.testing.assert_equal(2, 2)"),
    ("import numpy.testing as npt", "npt.assert_allclose([2], [2])"),
    ("from numpy import testing as npt", "npt.assert_array_equal([2], [2])"),
])
def test_recognizes_imported_numpy_assertions(imports, assertion, tmp_path):
    _write(tmp_path, "tests/test_numpy.py", f"{imports}\ndef test_value():\n    {assertion}\n")

    proposal, target = propose_tests(tmp_path, ".")

    assert proposal["status"] == "proposed"
    assert target["test_framework"] == "pytest"
    assert any("numpy" in line for line in proposal["inputs"])


@pytest.mark.parametrize("test_import,base", [
    ("from tests.base import BaseTest", "BaseTest"),
    ("from .base import BaseTest as Parent", "Parent"),
    ("import tests.base as helpers", "helpers.BaseTest"),
])
def test_resolves_local_unittest_base_classes(test_import, base, tmp_path):
    _write(tmp_path, "tests/__init__.py", "")
    _write(tmp_path, "tests/base.py", "import unittest\nclass Root(unittest.TestCase):\n    pass\nclass BaseTest(Root):\n    pass\n")
    _write(tmp_path, "tests/test_math.py", f"{test_import}\nclass MathChecks({base}):\n    def test_value(self):\n        self.assertEqual(2, 2)\n")

    proposal, target = propose_tests(tmp_path, ".")

    assert proposal["status"] == "proposed"
    assert target["test_framework"] == "unittest"
    assert "tests/base.py" in target["source_files"]


def test_does_not_treat_unknown_base_as_unittest(tmp_path):
    _write(tmp_path, "tests/base.py", "class BaseTest:\n    pass\n")
    _write(tmp_path, "tests/test_math.py", "from tests.base import BaseTest\nclass MathChecks(BaseTest):\n    def test_value(self):\n        self.assertEqual(2, 2)\n")

    proposal, target = propose_tests(tmp_path, ".")

    assert proposal["status"] == "needs_input"
    assert target is None


def test_keeps_subproject_cwd_and_binds_local_imports_and_conftest(tmp_path):
    _write(tmp_path, "pkg/conftest.py", "from helpers import fixture_value\n")
    _write(tmp_path, "pkg/helpers.py", "fixture_value = 2\n")
    _write(tmp_path, "pkg/src/calc/__init__.py", "from .add import add\n")
    _write(tmp_path, "pkg/src/calc/add.py", "def add(a, b):\n    return a + b\n")
    _write(tmp_path, "pkg/tests/conftest.py", "import third_party_fixture\n")
    _write(tmp_path, "pkg/tests/test_calc.py", "from calc import add\ndef test_add():\n    assert add(1, 1) == 2\n")

    proposal, target = propose_tests(tmp_path, "pkg")

    assert proposal["status"] == "proposed"
    assert target["cwd"] == "pkg"
    assert target["argv"][3] == "tests/test_calc.py"
    assert set(target["source_files"]) == {"pkg/conftest.py", "pkg/helpers.py", "pkg/src/calc/__init__.py", "pkg/src/calc/add.py", "pkg/tests/conftest.py", "pkg/tests/test_calc.py"}
    assert any("third_party_fixture" in line for line in proposal["inputs"])


@pytest.mark.parametrize("code", [
    "def test_empty():\n    pass\n",
    "assert True\ndef helper():\n    assert True\n",
    "def test_nested():\n    def never_called():\n        assert True\n",
    "class Checks:\n    def test_sum(self):\n        self.assertEqual(2, 2)\n",
    "class TestChecks:\n    def __init__(self):\n        pass\n    def test_sum(self):\n        assert True\n",
    "def test_bad(:\n    assert True\n",
])
def test_needs_input_when_no_collectable_test_has_assertions(code, tmp_path):
    _write(tmp_path, "tests/test_placeholder.py", code)

    proposal, target = propose_tests(tmp_path, ".")

    assert proposal["status"] == "needs_input"
    assert target is None


def test_ignores_other_directories_deep_trees_and_large_files(tmp_path):
    for name in ["examples/test_demo.py", ".venv/test_library.py", "tests/a/b/c/d/e/f/test_deep.py"]:
        _write(tmp_path, name, "def test_sum():\n    assert 2 == 2\n")
    _write(tmp_path, "tests/test_large.py", "#" + "x" * 40_000 + "\ndef test_sum():\n    assert 2 == 2\n")

    proposal, target = propose_tests(tmp_path, ".")

    assert proposal["status"] == "needs_input"
    assert target is None


def test_selects_deterministically_for_equal_sized_files(tmp_path):
    for name in ["tests/test_b.py", "tests/test_a.py"]:
        _write(tmp_path, name, "def test_sum():\n    assert 2 == 2\n")

    _, target = propose_tests(tmp_path, ".")

    assert target["source_ref"] == "tests/test_a.py"


@pytest.mark.parametrize("as_class", [False, True])
def test_limits_large_test_files_to_one_asserted_pytest_node(as_class, tmp_path):
    methods = "".join(f"def test_{index:03d}({'self' if as_class else ''}):\n    assert 2 == 2\n" for index in range(51))
    if as_class:
        methods = "class TestMany:\n" + "\n".join(f"    {line}" for line in methods.splitlines())
    _write(tmp_path, "tests/test_many.py", methods)

    proposal, target = propose_tests(tmp_path, ".")

    node = "tests/test_many.py::" + ("TestMany::" if as_class else "") + "test_000"
    assert proposal["status"] == "proposed"
    assert target["test_framework"] == "pytest"
    assert target["argv"][3] == node
    assert node in target["description"]
    assert target["source_ref"] == "tests/test_many.py"


def test_does_not_discover_outside_selected_project(tmp_path):
    _write(tmp_path, "test_outside.py", "def test_sum():\n    assert 2 == 2\n")
    root = tmp_path / "selected"
    root.mkdir()

    proposal, target = propose_tests(root, "..")

    assert proposal["status"] == "needs_input"
    assert target is None

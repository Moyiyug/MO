"""Windows retest3 (real 5.1.26100) leftovers: NativeCommandError records in stderr, workspace
root on PYTHONPATH for scripts under .mo/, verified non-zero exit reported as ok."""
import os
import subprocess
import sys

from mo_api.kernel.sandbox.runner import _tool_caches
from mo_api.kernel.textio import strip_native_error_records

RETEST3 = ("python : <string>:1: UserWarning: w\nAt line:1 char:391\n"
           "+ ... TCODE=$null;python -c \"import warnings,sys;warnings.warn('w');print(' ...\n"
           "+                 ~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~\n"
           "    + CategoryInfo          : NotSpecified: (<string>:1: UserWarning: w:String) [], RemoteException\n"
           "    + FullyQualifiedErrorId : NativeCommandError\n \n")


def test_strip_record_keeps_warning_text_and_drops_prelude():
    out = strip_native_error_records(RETEST3)
    assert "<string>:1: UserWarning: w" in out
    for junk in ("TCODE", "At line:", "CategoryInfo", "NativeCommandError", "python : ", "~~~"):
        assert junk not in out
    assert out.strip() == "<string>:1: UserWarning: w"


def test_strip_multiple_records_and_crlf():
    second = ("python :   warnings.warn('w')\n    + CategoryInfo          : NotSpecified: (:String) [], RemoteException\n"
              "    + FullyQualifiedErrorId : NativeCommandError\n")
    out = strip_native_error_records((RETEST3 + second).replace("\n", "\r\n"))
    assert "UserWarning: w" in out and "  warnings.warn('w')" in out and "CategoryInfo" not in out


def test_strip_leaves_ordinary_output_alone():
    text = "+ added line\nkey : value\nAt line:3 char:1\nok\n"
    assert strip_native_error_records(text) == text
    partial = "python : boom\n    + CategoryInfo : x\n"  # no FullyQualifiedErrorId -> untouched
    assert strip_native_error_records(partial) == partial


def test_workspace_root_on_pythonpath(tmp_path):
    env = _tool_caches(str(tmp_path), "linux")
    assert env["PYTHONPATH"] == str(tmp_path)
    assert _tool_caches("C:\\ws\\repro-1\\", "windows")["PYTHONPATH"] == "C:\\ws\\repro-1"


def test_script_under_mo_imports_repo_package(tmp_path):
    (tmp_path / "micrograd").mkdir()
    (tmp_path / "micrograd" / "__init__.py").write_text("X = 24.7041\n")
    (tmp_path / ".mo").mkdir()
    (tmp_path / ".mo" / "readme_example.py").write_text("import micrograd; print(micrograd.X)\n")
    env = {**os.environ, **_tool_caches(str(tmp_path), "linux")}
    r = subprocess.run([sys.executable, os.path.join(".mo", "readme_example.py")], cwd=tmp_path, env=env,
                       capture_output=True, text=True, check=False)
    assert r.returncode == 0, r.stderr
    assert "24.7041" in r.stdout

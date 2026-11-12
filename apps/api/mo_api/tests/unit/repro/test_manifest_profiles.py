from pathlib import Path

import pytest

from mo_api.repro import planner, probe


def test_static_metadata_recurses_without_losing_constraints(tmp_path):
    (tmp_path / "requirements.txt").write_text('-r deps/base.txt\n-c deps/limits.txt\n-r ../outside.txt\n')
    deps = tmp_path / "deps"
    deps.mkdir()
    (deps / "base.txt").write_text('Foo[fast]>=2,<3; python_version >= "3.11"\n-r ../requirements.txt\n')
    (deps / "limits.txt").write_text("foo<2.8\n")
    (tmp_path / "pyproject.toml").write_text(
        '[project]\nrequires-python=">=3.11,<3.13"\n'
        'dependencies=["bar>=1"]\n[project.optional-dependencies]\ntest=["pytest>=8"]\n'
    )
    (tmp_path / "src").mkdir()
    result = planner.plan(tmp_path)
    foo = next(req for req in result["requirements"] if req["name"] == "foo")
    assert foo["extras"] == ["fast"] and foo["specifier"] == "<3,>=2" and foo["marker"]
    assert result["constraints"][0]["specifier"] == "<2.8"
    assert result["optional_dependencies"]["test"][0]["name"] == "pytest"
    assert result["python_req"] == ">=3.11,<3.13"
    assert {item["reason"] for item in result["unresolved"]} >= {"include_cycle", "invalid_include"}
    assert result["layout"] == "src"
    selected = planner.resolve(tmp_path, python=None, os_name="windows", has_gpu=False, python_candidates=[
        {"path": "bad", "version": None},
        {"path": "new", "version": "3.13.1"},
        {"path": "valid", "version": "3.12.9"},
    ])
    assert selected["selected_python"]["path"] == "valid"
    assert selected["environment"]["manifest_hash"] == result["manifest_hash"]


def test_probe_reports_actual_interpreter_without_path_candidates():
    import sys

    matches = probe.probe(None, ["python"], which=lambda name: None)["python"]
    assert any(Path(candidate["path"]) == Path(sys.executable) and candidate["version"] for candidate in matches)
    assert all(Path(candidate["canonical_path"]).is_file() and len(candidate["sha256"]) == 64 for candidate in matches)


@pytest.mark.parametrize(("readme", "deps", "support"), [
    ("No GPU required. Runs on CPU.", "", "cpu_supported"),
    ("GPU optional", "", "cpu_supported"),
    ("Requires an NVIDIA GPU", "", "gpu_required"),
    ("Runs on CPU; GPU optional", "flash-attn==2.8.0", "conflicting"),
    ("We measured GPU performance", "", "unknown"),
])
def test_gpu_guidance_distinguishes_evidence_from_mentions(tmp_path, readme, deps, support):
    (tmp_path / "README.md").write_text(readme, encoding="utf-8")
    (tmp_path / "requirements.txt").write_text(deps, encoding="utf-8")
    result = planner.resolve(tmp_path, python="3.11.15", os_name="windows", has_gpu=False)
    assert result["gpu_support"] == support
    assert readme in result["gpu_mentions"]
    assert result["environment"]["gpu_support"] == support

def test_setup_cfg_subproject_and_dynamic_metadata_are_reported(tmp_path):
    project = tmp_path / "packages" / "example"
    project.mkdir(parents=True)
    (project / "setup.cfg").write_text(
        '[options]\npython_requires = <3.13\ninstall_requires =\n    bar>=1\n'
        '[options.extras_require]\nchecks =\n    pytest>=8; python_version >= "3.12"\n'
    )
    (project / "setup.py").write_text("raise RuntimeError('must never execute')")
    (project / "test_example.py").write_text("def test_truth(): assert True")
    result = planner.resolve(
        tmp_path, python="3.12.8", os_name="windows", has_gpu=False, extras=("checks",),
    )
    assert result["profile"]["id"] == "python-tests"
    assert result["profile"]["project_dir"] == "packages/example"
    assert any(row["reason"] == "dynamic_setup_py" for row in result["environment"]["unresolved"])
    assert {row["name"] for row in result["environment"]["requirements"] if row["active"]} == {"bar", "pytest"}


def test_requirements_exact_pin_conflicting_with_constraint_is_explicit(tmp_path):
    (tmp_path / "requirements.txt").write_text("-c requirements-limits.txt\nfoo==2\n")
    (tmp_path / "requirements-limits.txt").write_text("foo<2\n")
    result = planner.resolve(tmp_path, python="3.12.8", os_name="windows", has_gpu=False)
    assert [row["specifier"] for row in result["environment"]["requirements"]] == ["==2"]
    assert result["environment"]["resolution_status"] == "declared_conflict"
    assert result["conflicts"][0]["pkg"] == "foo"


def test_python_readme_recognizes_safe_script_template(tmp_path):
    (tmp_path / "script.py").write_text("print(123)")
    (tmp_path / "README.md").write_text("# Demo\n```bash\npython script.py --steps 4\n```\n")
    result = planner.resolve(tmp_path, python="3.12.8", os_name="windows", has_gpu=False)
    assert result["profile"]["id"] == "python-readme"
    assert result["profile"]["argv_template"] == ["{python}", "script.py", "--steps", "4"]

def test_selected_python_matches_running_host_fixture(tmp_path):
    import sys

    major, minor = sys.version_info[:2]
    (tmp_path / "pyproject.toml").write_text(f'[project]\nrequires-python="=={major}.{minor}.*"\n')
    actual = probe.probe(None, ["python"], which=lambda name: None)["python"]
    result = planner.resolve(
        tmp_path, python=None, os_name="windows", has_gpu=False, python_candidates=actual,
    )
    assert Path(result["selected_python"]["path"]) == Path(sys.executable)
    assert result["environment"]["resolution_status"] == "unchecked"


def test_install_failures_have_distinct_categories():
    from mo_api.repro.errors import classify

    fixtures = {
        "ERROR: ResolutionImpossible": "dep_conflict",
        "ERROR: No matching distribution found for package==1": "distribution_unavailable",
        "ERROR: Failed building wheel for package": "build_failed",
        "ERROR: Connection refused": "network",
        "ERROR: Permission denied": "permission_denied",
    }
    for stderr, expected in fixtures.items():
        assert classify(stderr)["category"] == expected

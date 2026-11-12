import asyncio
from pathlib import Path

import pytest

from mo_api.repro import compare, errors, planner, probe
from mo_api.repro.credentials import CredentialStore, redact
from mo_api.repro.flow import Evidence, Flow, FlowError
from mo_api.repro.tools import SKILLS, repro_tools, skill_text


@pytest.mark.parametrize("text,cat", [
    ("Traceback\nModuleNotFoundError: No module named 'cv2'", "missing_pkg"),
    ("AssertionError: Torch not compiled with CUDA enabled", "no_gpu"),
    ("RuntimeError: CUDA out of memory. Tried to allocate 2.00 GiB", "oom"),
    ("ERROR: ResolutionImpossible: for help visit", "dep_conflict"),
    ("AttributeError: module 'numpy' has no attribute 'float'", "dep_conflict"),
    ("error: Microsoft Visual C++ 14.0 or greater is required.", "toolchain_missing"),
    ("FileNotFoundError: [Errno 2] No such file or directory: 'data/train.csv'", "missing_data"),
    ("OSError: checkpoints/model.pth not found", "missing_weights"),
    ("requests.exceptions.ConnectionError: Max retries exceeded", "network"),
    ("UnicodeDecodeError: 'gbk' codec can't decode byte", "path_encoding"),
    ("huggingface_hub.utils.GatedRepoError: 401 Client Error", "auth_required"),
    ("main.py: error: unrecognized arguments: --foo", "readme_outdated"),
    ("PermissionError: [Errno 13] Permission denied: '/usr/lib/x'", "permission_denied"),
    ("something weird happened", "unknown"),
])
def test_classify_rules(text, cat):
    res = errors.classify(text)
    assert res["category"] == cat
    assert res["category"] in errors.CATEGORIES
    if cat != "unknown":
        assert res["suggested_fixes"] and res["evidence_lines"]


def test_classify_maps_import_to_pip_name():
    assert errors.classify("No module named 'sklearn'")["extra"]["pip_name"] == "scikit-learn"
    assert errors.classify("No module named 'yaml.loader'")["extra"]["pip_name"] == "pyyaml"


@pytest.fixture
def repo(tmp_path):
    r = tmp_path / "repo"
    r.mkdir()
    (r / "README.md").write_text(
        "# Demo\nRequires Python 3.9 and a CUDA GPU.\n```bash\npip install -r requirements.txt\npython train.py --epochs 10\n```\n"
        "Download data from https://zenodo.org/record/1/files/data.zip\n\n"
        "| Model | Accuracy | F1 |\n|---|---|---|\n| Ours | 92.3 | 0.88 |\n| Base | 90.1 | 0.85 |\n", encoding="utf-8")
    (r / "requirements.txt").write_text("torch==1.8.0\nnumpy==1.19.5\nscikit-learn>=0.24 # x\ntriton\n")
    (r / "train.py").write_text("print('ok')\n")
    return r


def test_repo_plan_reads_readme_and_deps(repo):
    p = planner.plan(repo)
    assert p["readme"] == "README.md" and "requirements.txt" in p["deps_files"]
    assert p["python_req"] == "3.9"
    assert "python train.py --epochs 10" in p["readme_commands"]
    assert "train.py" in p["entrypoints"]
    assert p["gpu_mentions"] and p["data_urls"] and p["open_questions"]
    assert {r["pkg"] for r in p["windows_risks"]} == {"triton"}


def test_dep_resolve_platform_layout(repo):
    win = planner.resolve(repo, python="3.12", os_name="windows", has_gpu=False)
    lin = planner.resolve(repo, python="3.12", os_name="linux", has_gpu=False)
    assert win["venv_python"].endswith(r"Scripts\python.exe") and lin["venv_python"] == ".venv/bin/python"
    assert lin["environment"]["resolution_status"] == "unchecked"
    assert lin["environment"]["package_indexes"] == []
    assert lin["conflicts"] == []
    assert lin["profile"]["id"] == "python-ml-cpu" and lin["profile"]["unsupported"]
    assert win["windows_risks"] and not lin["windows_risks"]
    assert lin["python_wanted"] == "3.9"


def test_env_probe_shapes(tmp_path):
    out = probe.probe(str(tmp_path), which=lambda name: None)
    assert out["gpu"] == [] and "none" in out["gpu_summary"]
    assert out["os"]["venv_bin"] in ("bin", "Scripts")
    assert out["disk_free_gb"] is not None


def test_flow_requires_evidence_and_downgrades():
    f = Flow(os_name="windows", has_gpu=False)
    assert f.enter("plan") == ["readme-to-plan"]
    f.enter("probe")
    assert "windows-quirks" in f.enter("setup")
    with pytest.raises(FlowError):
        f.enter("experiment")  # no verified smoke yet
    assert "scale-down" in f.enter("smoke")
    assert f.judge("reproduced") == ("not_reproduced", f.judge("reproduced")[1])
    f.record(Evidence("smoke", "python smoke.py", 0, True, {"regex": True}))
    assert f.judge("reproduced")[0] == "partially_reproduced"
    f.enter("experiment")
    f.record(Evidence("experiment", "python train.py", 0, True, metrics={"acc": 0.9}))
    assert f.judge("reproduced")[0] == "partially_reproduced"
    assert f.judge("reproduced", target_verified=True) == ("reproduced", None)
    with pytest.raises(FlowError):
        Flow().enter("experiment")


def test_flow_diagnose_mode_never_executes():
    f = Flow(mode="diagnose")
    assert f.enter("plan") == ["diagnose-only"]
    with pytest.raises(FlowError):
        f.enter("setup")
    assert f.judge("reproduced")[0] == "diagnosed"


def test_approved_fixed_target_intake_reuses_plan_and_verified_observation(tmp_path):
    from mo_api.repro.service import ReproRun, ReproService

    target = {"argv": ["python", "target.py"], "cwd": "."}
    run = ReproRun("run", "project", "fixed", "", None, "", tmp_path, status="running",
                   verification_target=target, plan={"version": 1, "target": target})
    run.flow.enter("plan")

    prompt = ReproService()._intake_message(run)

    assert "请从 repro_stage('probe') 开始" in prompt
    assert "无需重新编写计划" in prompt
    assert "复用该次观测" in prompt and "不重复执行固定命令" in prompt
    assert "新增命令、安装、下载仍需单独确认" in prompt


def test_revised_venv_plan_starts_after_the_server_environment_check(tmp_path):
    from mo_api.repro.service import ReproRun, ReproService

    target = {"argv": [".venv/Scripts/python.exe", "target.py"], "cwd": "."}
    plan = {"version": 2, "target": target, "environment": {"workspace_venv": {"manifest_hash": "a" * 64}}}
    run = ReproRun("run", "project", "fixed", "", None, "", tmp_path, status="running",
                   verification_target=target, plan=plan)
    run.flow.enter("plan")

    prompt = ReproService()._intake_message(run)

    assert "请从 repro_stage('setup') 开始" in prompt
    assert "已绑定工作区虚拟环境" in prompt
    assert "不再探测或创建环境" in prompt
    assert "复用该次观测" in prompt


def test_recovered_fixed_target_keeps_previous_commands_as_history(tmp_path):
    from mo_api.repro.service import ReproRun, ReproService

    target = {"argv": ["python", "target.py"], "cwd": "."}
    old_notes = "版本 1 曾要求先安装依赖"
    plan = {"version": 2, "target": target, "environment": {}, "recovery": {"previous_status": "cancelled"},
            "notes": old_notes}
    run = ReproRun("run", "project", "fixed", "", None, old_notes, tmp_path,
                   status="running", verification_target=target, plan=plan)
    run.flow.enter("plan")

    prompt = ReproService()._intake_message(run)

    assert "前次尝试的说明仅供理解历史" in prompt
    assert f"前次尝试的历史说明：\n{old_notes}" in prompt
    assert prompt.count(old_notes) == 1
    assert "请从 repro_stage('setup') 开始" in prompt
    assert "新版计划未要求环境准备时，直接验证固定目标" in prompt
    assert "不要重放已取消或状态未知的命令" in prompt


async def test_experiment_stage_points_to_intact_fixed_target_evidence(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from mo_api.repro import tools
    from mo_api.repro.service import ReproRun
    from mo_api.repro.verification import save_logs, snapshot_sources

    (tmp_path / "target.py").write_text("print('ok')\n", encoding="utf-8")
    target = {"kind": "test_suite", "description": "Run the approved smoke target", "stdout_regex": "^ok$",
              "source_ref": "target.py", "source_files": ["target.py"], "argv": ["python", "target.py"]}
    run = ReproRun("run", "project", "fixed", "", None, "", tmp_path, verification_target=target)
    monkeypatch.setattr(run, "_db_run", lambda: None)
    for stage in ("plan", "probe", "setup", "smoke"):
        run.flow.enter(stage)
    run.target_source_hashes = snapshot_sources(run)
    logs = save_logs(tmp_path, "verified-step", {"stdout": "ok\n", "stderr": ""})
    run.flow.record(Evidence("smoke", "python target.py", 0, True, step_id="verified-step",
                             logs=logs, target_checks={"target:sources": True}))
    ctx = SimpleNamespace(services={"repro_run": run})

    result = await tools._stage(ctx, tools.StageArgs(stage="experiment"))
    assert result["verified_target"]["step_id"] == "verified-step"
    assert "repro_report" in result["next_action"]
    assert "不重复执行" in result["next_action"]

    (tmp_path / logs["stdout"]["path"]).write_text("changed\n", encoding="utf-8")
    stale = await tools._stage(ctx, tools.StageArgs(stage="compare"))
    assert "verified_target" not in stale


def test_numbers_and_compare(repo):
    claims = compare.readme_numbers(repo, "accuracy ours")
    vals = {(c["metric"], c["value"]) for c in claims}
    assert ("Accuracy", 92.3) in vals and ("F1", 0.88) in vals
    sample = [{"metric": "Accuracy", "paper": 92.3, "ours": 91.0},
                           {"metric": "F1", "paper": 0.88, "ours": 0.5, "higher_is_better": True},
                           {"metric": "x", "paper": 1.0}]
    out = compare.compare(sample)
    rows = {r["metric"]: r for r in out["rows"]}
    assert rows["Accuracy"]["within_tol"] is True and rows["F1"]["within_tol"] is False
    assert rows["F1"]["direction"] == "worse" and rows["x"]["within_tol"] is None
    assert out["comparable"] is True and "1/2" in out["summary"]
    scaled = compare.compare(sample, scale_note="1 epoch")
    assert scaled["comparable"] is False and scaled["compared"] == 0
    assert all(r["within_tol"] is None for r in scaled["rows"])


def test_credentials_memory_and_redact():
    s = CredentialStore()
    s._kr, s.backend = None, "memory"
    ref = s.put("hf_token", "hf_secret_value")
    assert ref == "cred:hf_token" and s.get(ref) == "hf_secret_value"
    with pytest.raises(ValueError):
        s.put("bad name!", "x")
    assert redact("token=hf_secret_value", ["hf_secret_value"]) == "token=***"


def test_tools_and_skills_catalog():
    names = [t.name for t in repro_tools()]
    for n in ("env_probe", "repo_plan", "dep_resolve", "fetch_asset", "classify_error", "run_and_verify",
              "paper_numbers", "compare_results", "repro_report", "ask_user", "fix_log", "repro_stage", "load_skill"):
        assert n in names
    assert set(SKILLS) == {"readme-to-plan", "python-ml-setup", "cuda-troubleshoot", "windows-quirks", "scale-down",
                           "data-and-weights", "diagnose-only", "honest-reporting"}
    for s in SKILLS:
        assert skill_text(s).startswith(f"# skill: {s}")


def test_judge_downgrades_scaled_or_off_tolerance():
    from mo_api.repro.flow import Evidence, Flow

    f = Flow(mode="reproduce", os_name="linux", has_gpu=False)
    f.evidence.append(Evidence(stage="experiment", cmd="python train.py", exit_code=0, verified=True, metrics={"acc": .9}))
    assert f.judge("reproduced", target_verified=True) == ("reproduced", None)
    assert f.judge("reproduced", scaled=True)[0] == "partially_reproduced"
    assert f.judge("reproduced", off_tolerance=True)[0] == "partially_reproduced"


def test_shell_rules_cover_run_and_verify():
    from mo_api.kernel.permissions.tiers import PermissionTable

    t = PermissionTable()
    assert t.decide("run_and_verify", "exec", {"cmd": "rm -rf / --no-preserve-root"})[0] == "deny"
    assert t.decide("run_and_verify", "exec", {"cmd": "sudo apt install x"})[0] == "ask"
    assert t.decide("run_and_verify", "exec", {"cmd": "python train.py"})[0] == "allow"


def test_run_and_verify_anchors_leading_cd_at_repo_root(tmp_path, monkeypatch):
    import asyncio
    from types import SimpleNamespace

    import pytest

    from mo_api.kernel.tools.schema import ToolError
    from mo_api.repro import tools as T

    seen = []

    async def fake_bash(ctx, args):
        seen.append((args.command, args.cwd))
        return {"outcome": "failed", "exit_code": 1, "stdout": "",
                "stderr": "FileNotFoundError: [Errno 2] No such file or directory: '../data/cora/cora.content'"}

    monkeypatch.setattr(T, "bash_handler", fake_bash)
    steps = []
    run = SimpleNamespace(flow=SimpleNamespace(os_name="linux", stage="experiment", record=lambda e: None),
                          begin_step=lambda *a: steps.append(a) or {}, end_step=lambda *a, **k: None,
                          execution_policy={}, check_scale_choice=lambda _: None, _db_step=lambda step: None, _db_run=lambda: None)
    ctx = SimpleNamespace(services={"repro_run": run}, workspace=str(tmp_path), call_id="c1", session_id="s")
    (tmp_path / "sub").mkdir()
    out = asyncio.run(T._run_and_verify(ctx, T.RunVerifyArgs(cmd="cd sub && python x.py", cwd="sub")))
    assert seen[-1] == ("cd sub && python x.py", ".")
    assert any("忽略 cwd" in n for n in out["notes"])
    out = asyncio.run(T._run_and_verify(ctx, T.RunVerifyArgs(cmd="python x.py", cwd="sub")))
    assert seen[-1] == ("python x.py", "sub") and any("相对路径" in n for n in out["notes"])
    with pytest.raises(ToolError):
        asyncio.run(T._run_and_verify(ctx, T.RunVerifyArgs(cmd="python x.py", cwd="nope")))


def test_long_run_requires_scale_card(tmp_path, monkeypatch):
    import asyncio
    from types import SimpleNamespace

    import pytest

    from mo_api.kernel.tools.schema import ToolError
    from mo_api.repro import tools as T
    from mo_api.repro.execution_policy import scale_answer
    from mo_api.repro.service import ReproRun

    outcome = {"v": "timeout"}

    async def fake_bash(ctx, args):
        return {"outcome": outcome["v"], "exit_code": 124 if outcome["v"] == "timeout" else 0, "stdout": "", "stderr": ""}

    monkeypatch.setattr(T, "bash_handler", fake_bash)
    run = ReproRun("run", "project", "test", "", None, "", tmp_path)
    monkeypatch.setattr(run, "_db", lambda _: None)
    ctx = SimpleNamespace(services={"repro_run": run}, workspace=str(tmp_path), call_id="c", session_id="s")
    rv = lambda **k: asyncio.run(T._run_and_verify(ctx, T.RunVerifyArgs(cmd="python train.py", **k)))
    with pytest.raises(ToolError) as e:  # estimate over the per-call limit: ask first
        rv(timeout_s=1800, estimated_s=6000)
    assert e.value.code == "ASK_SCALE_FIRST"
    with pytest.raises(ToolError) as e:  # long run under a generous self-chosen timeout (pyGAT e2e)
        rv(timeout_s=1700, estimated_s=1500)
    assert e.value.code == "ASK_SCALE_FIRST"
    with pytest.raises(ToolError) as e:  # long ceiling in the experiment stage, estimate too low (pyGAT e2e #2)
        rv(timeout_s=1500, estimated_s=600)
    assert e.value.code == "ASK_SCALE_FIRST"
    run.questions.clear()
    rv(timeout_s=600)
    assert run.execution_policy["previous_timeout"]
    with pytest.raises(ToolError):  # ... so the next run must ask first
        rv(timeout_s=600)
    card, = run.pending_questions()
    card["answer"] = "run"
    scale_answer(run, card, "run", "answer-event")
    outcome["v"] = "ok"
    rv(timeout_s=600)
    assert run.execution_policy["scale"]["invalidated"] == "used"


def test_relative_path_hint_for_unquoted_error_and_cmd_cd(tmp_path, monkeypatch):
    """pyGAT e2e #2: `cd runs/smoke && python ../../train.py` with no cwd failed with an unquoted
    "FileNotFoundError: ./data/cora/cora.content not found." and got no hint; the agent then
    blamed the sandbox and stopped."""
    import asyncio
    from types import SimpleNamespace

    from mo_api.repro import tools as T

    async def fake_bash(ctx, args):
        return {"outcome": "failed", "exit_code": 1, "stdout": "",
                "stderr": "FileNotFoundError: ./data/cora/cora.content not found."}

    monkeypatch.setattr(T, "bash_handler", fake_bash)
    run = SimpleNamespace(flow=SimpleNamespace(os_name="linux", stage="smoke", record=lambda e: None),
                          begin_step=lambda *a: {}, end_step=lambda *a, **k: None,
                          execution_policy={}, check_scale_choice=lambda _: None, _db_step=lambda step: None, _db_run=lambda: None)
    ctx = SimpleNamespace(services={"repro_run": run}, workspace=str(tmp_path), call_id="c1", session_id="s")
    (tmp_path / "runs" / "smoke").mkdir(parents=True)
    out = asyncio.run(T._run_and_verify(ctx, T.RunVerifyArgs(cmd="cd runs/smoke && python ../../train.py")))
    assert any("相对路径" in n and "不是沙箱问题" in n for n in out["notes"])
    assert T._REL_PATH_ERR.search("FileNotFoundError: ./data/x not found.")
    assert not T._REL_PATH_ERR.search("FileNotFoundError: /abs/data/x not found.")


def test_background_launch_rejected_and_timeout_reasks(tmp_path, monkeypatch):
    """pyGAT e2e #3: after a 1500s timeout (scale already chosen) the agent relaunched with
    `nohup … &`; bwrap's pid namespace killed it instantly while the call reported success."""
    import asyncio
    from types import SimpleNamespace

    import pytest

    from mo_api.kernel.tools.schema import ToolError
    from mo_api.repro import tools as T
    from mo_api.repro.service import ReproRun

    for bg in ("nohup python train.py > log 2>&1 &\necho ok", "python t.py &", "setsid python t.py"):
        assert T._BACKGROUND.search(bg), bg
    for fg in ("python t.py > log 2>&1", "a && b", "python t.py &> log", "cmd >&2"):
        assert not T._BACKGROUND.search(fg), fg

    async def fake_bash(ctx, args):
        return {"outcome": "timeout", "exit_code": 124, "stdout": "", "stderr": ""}

    monkeypatch.setattr(T, "bash_handler", fake_bash)
    run = ReproRun("run", "project", "test", "", None, "", tmp_path)
    monkeypatch.setattr(run, "_db", lambda _: None)
    ctx = SimpleNamespace(services={"repro_run": run}, workspace=str(tmp_path), call_id="c", session_id="s")
    rv = lambda cmd, **k: asyncio.run(T._run_and_verify(ctx, T.RunVerifyArgs(cmd=cmd, **k)))
    with pytest.raises(ToolError) as e:
        rv("nohup python train.py > log 2>&1 &")
    assert e.value.code == "BACKGROUND_UNSUPPORTED"
    rv("python train.py", timeout_s=600)  # times out even though the user already picked a scale ...
    with pytest.raises(ToolError) as e:  # ... so ask again before the next run
        rv("python train.py", timeout_s=600)
    assert e.value.code == "ASK_SCALE_FIRST"


def test_run_and_verify_expected_nonzero_exit_preserves_execution_outcome(tmp_path, monkeypatch):
    """An expected non-zero exit passes verification without rewriting the process outcome."""
    from types import SimpleNamespace

    from mo_api.repro import tools as T

    code = {"v": 3}

    async def fake_bash(ctx, args):
        return {"outcome": "failed", "exit_code": code["v"], "stdout": "", "stderr": ""}

    monkeypatch.setattr(T, "bash_handler", fake_bash)
    run = SimpleNamespace(flow=SimpleNamespace(os_name="windows", stage="smoke", record=lambda e: None),
                          begin_step=lambda *a: {}, end_step=lambda *a, **k: None,
                          execution_policy={}, check_scale_choice=lambda _: None, _db_step=lambda step: None, _db_run=lambda: None)
    ctx = SimpleNamespace(services={"repro_run": run}, workspace=str(tmp_path), call_id="c1", session_id="s")
    args = T.RunVerifyArgs(cmd='python -c "import sys;sys.exit(3)"', expect={"exit_code": 3})
    out = asyncio.run(T._run_and_verify(ctx, args))
    assert out["verified"] is True and out["exit_code"] == 3 and out["outcome"] == "failed"
    code["v"] = 4
    out = asyncio.run(T._run_and_verify(ctx, args))
    assert out["verified"] is False and out["outcome"] == "failed"


def test_public_run_redacts_question_display_and_fix_rollback_without_changing_choices(tmp_path):
    from mo_api.repro.public_view import public_run_view
    from mo_api.repro.service import ReproRun

    run = ReproRun("run", "project", "test", "", None, "", tmp_path, status="needs_user", question_rounds=2)
    private_path = r"D:\private-fixture\diagnostic.py"
    unsafe = f"Check {private_path} with token=fixture_secret_123"
    choice = "opaque:keep-this-answer"
    card = {"id": "dataset", "kind": "choice", "question": unsafe, "why": unsafe, "round": 2, "answer": None,
            "default": choice, "options": [{"value": choice, "label": unsafe}]}
    past = {**card, "round": 1, "answer": choice, "answer_display": unsafe}
    run.questions = [past, card]
    run.fixes = [{"id": "fix", "change": "Change recorded", "rollback_cmd": unsafe}]
    run.plan = {"target": {"argv": [r"C:\Python\python.exe", "verify.py"]}, "hash": "bound-plan"}

    view = public_run_view(run)

    assert view["plan"] == run.plan
    assert view["questions"][0]["answer"] == choice
    assert "[已隐藏路径]" in view["fixes"][0]["rollback_cmd"]
    for question in [*view["questions"], *view["pending_questions"]]:
        assert question["default"] == question["options"][0]["value"] == choice
        for value in (question["question"], question["why"], question["options"][0]["label"],
                      question.get("answer_display", ""), view["fixes"][0]["rollback_cmd"]):
            assert private_path not in value and "fixture_secret_123" not in value
    assert run.questions[0]["answer_display"] == card["why"] == run.fixes[0]["rollback_cmd"] == unsafe

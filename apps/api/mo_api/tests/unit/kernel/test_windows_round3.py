"""Windows retest2 round-3 fixes: BOM/UTF-16 logs, PS 5.1 error-record noise, redirect dirs,
unverified-success repeat guard, .env workspace root (all testable off Windows)."""
import asyncio
from pathlib import Path

import pytest
from pydantic import BaseModel

from mo_api.kernel import workspace_root as W
from mo_api.kernel.textio import clean_ps_noise, decode_bytes, read_text_auto
from mo_api.repro.tools import _ensure_redirect_dirs, _metrics

PS51_TEE = ("python : C:\\pygcn\\utils.py:30: UserWarning: sparse\n"
            "At line:1 char:1\n"
            "+ python train.py 2>&1 | Tee-Object runs\\e2e\\log.txt\n"
            "+ ~~~~~~~~~~~~~~~~~~~~~~\n"
            "    + CategoryInfo          : NotSpecified: (C:\\...:String) [], RemoteException\n"
            "    + FullyQualifiedErrorId : NativeCommandError\n"
            " \nEpoch: 0200 loss_train: 0.3911\nTest set results: loss= 0.7166 accuracy= 0.8340\n")


@pytest.mark.parametrize("enc,bom", [("utf-16-le", b"\xff\xfe"), ("utf-16-be", b"\xfe\xff"),
                                     ("utf-8", b"\xef\xbb\xbf"), ("utf-8", b""), ("utf-16-le", b"")])
def test_decode_bytes_handles_ps51_encodings(enc, bom, tmp_path):
    text = "Test set results: loss= 0.7166 accuracy= 0.8340\n准确率"
    data = bom + text.encode(enc)
    assert decode_bytes(data) == text
    (tmp_path / "log.txt").write_bytes(data)
    assert read_text_auto(tmp_path / "log.txt") == text


def test_read_tool_decodes_utf16_log(tmp_path):
    from types import SimpleNamespace

    from mo_api.kernel.tools.builtin import files

    (tmp_path / "log.txt").write_bytes(b"\xff\xfe" + "accuracy= 0.8340\n".encode("utf-16-le"))
    ctx = SimpleNamespace(workspace=str(tmp_path), services={}, session_id="s", call_id="c")
    spec = next(s for s in vars(files).values() if getattr(s, "name", None) == "read")
    out = asyncio.run(spec.handler(ctx, spec.args_model(path="log.txt")))
    assert "accuracy= 0.8340" in str(out) and "\x00" not in str(out)


def test_clean_ps_noise_and_metrics():
    clean = clean_ps_noise(PS51_TEE)
    assert "At line" not in clean and "CategoryInfo" not in clean and "~~~" not in clean
    assert clean.startswith("C:\\pygcn\\utils.py:30: UserWarning")
    assert _metrics(clean, ["accuracy", "loss"]) == {"accuracy": 0.834, "loss": 0.7166}
    assert _metrics("Test set results: loss= 0.7166 accuracy= 0.8340", ["accuracy"]) == {"accuracy": 0.834}


def test_redirect_parent_dirs_created_inside_workspace_only(tmp_path):
    made = _ensure_redirect_dirs(tmp_path, tmp_path,
                                 "python train.py 2>&1 | Tee-Object -FilePath runs\\e2e\\log.txt; "
                                 "a > out/x.txt; b 2>&1 | tee -a 'logs/z.log'; c > $null; d >> ../esc/x; "
                                 "e | Out-File runs/o/f.txt; f 2>&1 > C:\\abs\\x")
    assert made == ["runs/e2e", "out", "logs", "runs/o"]
    assert (tmp_path / "runs" / "e2e").is_dir() and not (tmp_path.parent / "esc").exists()
    assert _ensure_redirect_dirs(tmp_path, tmp_path, "a 2>&1 | Tee-Object runs\\e2e\\log.txt") == []


def _rv_guard():
    from mo_api.kernel.tools.schema import ToolSpec
    from mo_api.repro.service import ReproRun, _guard_repeats

    class E(BaseModel):
        regex: str = ""

    class A(BaseModel):
        cmd: str
        expect: E = E()

    async def h(ctx, a):
        ok = a.expect.regex == "accuracy"
        return {"verified": ok, "unverified_success": not ok, "checks": {"regex": ok},
                "stdout_tail": "Test set results: loss= 0.7166 accuracy= 0.8340", "stderr_tail": ""}

    run = ReproRun.__new__(ReproRun)
    run._repeat = {}
    run.__dict__.setdefault("_repeat_err", {})
    return _guard_repeats(ToolSpec("run_and_verify", "d", A, h), run), A, E


def test_unverified_success_hints_verifier_not_last_error():
    from mo_api.kernel.tools.schema import ToolError

    rv, A, E = _rv_guard()
    bad = A(cmd="python train.py", expect=E(regex="Accuracy: \\d"))
    asyncio.run(rv.handler(None, bad))
    asyncio.run(rv.handler(None, bad))
    with pytest.raises(ToolError) as ei:
        asyncio.run(rv.handler(None, bad))
    assert "exit 0" in ei.value.message and "accuracy= 0.8340" not in ei.value.message
    assert "expect" in ei.value.resolution
    # fixing the verifier is a new call, not a doom loop
    assert asyncio.run(rv.handler(None, A(cmd="python train.py", expect=E(regex="accuracy"))))["verified"]


def test_workspace_root_reads_repo_dotenv_only_when_env_lacks_key(tmp_path, monkeypatch):
    env = tmp_path / ".env"
    env.write_text("\ufeffOTHER=1\nexport MO_KERNEL_WORKSPACE_ROOT='C:\\ws' # comment\nDEEPSEEK_API_KEY=x\n", encoding="utf-8")
    assert W.dotenv_root(env) == "C:\\ws"
    assert W.dotenv_root(tmp_path / "missing") is None
    monkeypatch.setattr(W, "dotenv_root", lambda path=None: str(tmp_path / "from-dotenv"))
    monkeypatch.delenv("MO_KERNEL_WORKSPACE_ROOT", raising=False)
    W.reset_cache()
    try:
        info = W.resolve(windows=False)
        assert str(tmp_path / "from-dotenv") in str(info.root if hasattr(info, "root") else info)
    finally:
        W.reset_cache()

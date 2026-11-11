"""Bounded local reproduction acceptance. Explicit --live enables paid model calls.

Uses a supplied, already cached micrograd checkout; no clone, dependency installation,
dataset download or training. Database/session/evidence files live under --output.
Windows workspaces use a dedicated, user-owned validation directory so the confined
runner can label it; its exact location is recorded in environment.json.
"""
from __future__ import annotations

import argparse
import asyncio
from dataclasses import asdict
import hashlib
import json
import logging
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "apps/api"))
COMMIT = "7bc720e951fe422b8f8814aa5aa1b64121d26b4c"


def save(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, default=str), encoding="utf-8")


def environment(out):
    from dotenv import load_dotenv

    load_dotenv(ROOT / ".env", override=False)
    out.mkdir(parents=True, exist_ok=True)
    workspace = out / "workspaces"
    if sys.platform == "win32":
        identity = hashlib.sha256(str(out).encode("utf-8")).hexdigest()[:16]
        workspace = Path(os.environ["LOCALAPPDATA"]) / "MO" / "validation" / identity
    workspace.mkdir(parents=True, exist_ok=True)
    os.environ.update(DATABASE_URL="sqlite:///" + (out / "acceptance.db").as_posix(),
                      RUNTIME_DIR=str(out / "runtime"), MO_AGENT_KERNEL="1",
                      MO_KERNEL_WORKSPACE_ROOT=str(workspace),
                      MO_KERNEL_SESSION_DIR=str(out / "sessions"))
    logging.disable(logging.CRITICAL)
    from mo_api.kernel.workspace_root import resolve
    root = resolve()
    if root.fallback or root.effective is None or Path(root.effective).resolve() != workspace.resolve():
        raise RuntimeError("acceptance workspace unavailable; refusing a shared fallback")
    save(out / "environment.json", {"workspace": root.to_dict(), "python": sys.version})
    from mo_api.storage.db import init_db
    init_db()


def sample(source, out):
    head = subprocess.check_output(["git", "-C", str(source), "rev-parse", "HEAD"], text=True).strip()
    if head != COMMIT:
        raise ValueError("micrograd commit does not match the reviewed acceptance fixture")
    if subprocess.check_output(["git", "-C", str(source), "diff", "--name-only"], text=True).strip():
        raise ValueError("micrograd tracked files changed; review the fixture first")
    dest = out / "samples" / "micrograd 实验"
    dest.mkdir(parents=True, exist_ok=True)
    tracked = subprocess.check_output(["git", "-C", str(source), "ls-files", "-z"], text=True)
    for name in tracked.split("\0"):
        if not name:
            continue
        rel = Path(name)
        if rel.is_absolute() or ".." in rel.parts or (source / rel).is_symlink():
            raise ValueError("unsafe fixture path")
        (dest / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source / rel, dest / rel)
    readme = (dest / "README.md").read_text(encoding="utf-8")
    match = re.search(r"```python\n(.*?)```", readme, re.S)
    if not match:
        raise ValueError("README example missing")
    code = match[1]
    return dest, {"kind": "readme_example", "description": "micrograd README 前向值及两个梯度（不含训练）",
                  "source_ref": f"README.md:{readme[:match.start()].count(chr(10)) + 1}",
                  "source_files": ["README.md", "micrograd/engine.py"], "argv": ["python", "-c", code],
                  "metrics": [{"name": n, "value": v, "tolerance": 0, "stdout_line": line}
                              for line, n, v in [(1, "forward", 24.7041), (2, "grad_a", 138.8338),
                                                  (3, "grad_b", 645.5773)]]}


async def history(out):
    from fastapi import FastAPI
    from httpx import ASGITransport, AsyncClient
    from mo_api.repro.routes import router

    app = FastAPI()
    app.include_router(router)
    rows = json.loads((out / "results.json").read_text(encoding="utf-8"))
    result = []
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        listing = await client.get("/repro/runs")
        assert listing.status_code == 200
        for row in rows:
            rid = row["run_id"]
            detail = await client.get(f"/repro/runs/{rid}")
            report = await client.get(f"/repro/runs/{rid}/report")
            bundle = await client.get(f"/repro/runs/{rid}/bundle")
            assert detail.status_code == report.status_code == bundle.status_code == 200
            assert detail.json()["verdict"] == row["verdict"]
            assert report.text == (out / f"{row['case']}-report.md").read_text(encoding="utf-8")
            (out / f"{row['case']}-bundle.zip").write_bytes(bundle.content)
            result.append({"run_id": rid, "detail": detail.status_code, "report": report.status_code,
                           "bundle": bundle.status_code, "verdict": detail.json()["verdict"]})
    save(out / "restart-read.json", result)
    print(json.dumps({"restart_reads": result}, ensure_ascii=False), flush=True)


async def run_case(service, out, case, source, target):
    from mo_api.adapters.model_gateway.gateway import get_model_gateway
    from mo_api.kernel.limits import Limits, estimate_cost
    from mo_api.kernel.messages import Usage
    from mo_api.kernel.provider import GatewayProvider
    from mo_api.kernel.session.store import SessionStore

    base = GatewayProvider(get_model_gateway())

    class BoundedProvider:
        def __init__(self):
            self.calls, self.usage, self.start = 0, Usage(), time.monotonic()

        async def complete(self, *args, **kwargs):
            if self.calls >= 24 or estimate_cost(self.usage) >= .05 or time.monotonic() - self.start >= 210:
                raise RuntimeError("acceptance model budget exhausted")
            self.calls += 1
            async with asyncio.timeout(50):
                result = await base.complete(*args, **kwargs)
            self.usage = self.usage + result.usage
            print(json.dumps({"case": case, "call": self.calls, "tools": [c.name for c in result.tool_calls]}), flush=True)
            return result

    preview = await asyncio.to_thread(service.sources().preview, str(source))
    imported = await asyncio.to_thread(service.sources().import_source, preview["preview_id"], preview["manifest_hash"])
    notes = ("本次只验证已固定目标，使用已绑定的解释器；不安装、不下载、不训练、不修改来源文件。"
             "按阶段推进，环境预检已经完成。使用目标原样 argv，timeout_s=15。"
             "expect.metrics 使用目标的指标名称，compare_results 用返回的 observation_id。"
             "有明确受阻原因时直接报告 blocked。请在 18 次模型响应内收尾。")
    run = await service.create_planned(imported["source_id"], verification_target=target, notes=notes)
    save(out / f"{case}-plan.json", run.to_dict(full=True))
    assert run.status == "awaiting_approval" and run.task is None and not run.steps
    service.approve(run.id, run.plan["version"], run.plan["hash"])
    assert run.status == "approved" and run.task is None
    provider = BoundedProvider()
    original_setup = service._setup_session

    async def setup(active, model, store):
        await original_setup(active, model, store)
        async def reject(_request):
            return "rejected"
        active.session.services["approvals"].add_answerer(reject, prepend=True)
    service._setup_session = setup
    try:
        await service.execute(run.id, run.plan["version"], run.plan["hash"], provider=provider,
                              limits=Limits(max_steps=24, max_cost_usd=.05, wall_clock_s=210),
                              store=SessionStore(out / "sessions"))
        async with asyncio.timeout(240):
            await run.task
    finally:
        service._setup_session = original_setup
    data = run.to_dict(full=True)
    save(out / f"{case}-run.json", data)
    if run.report_md:
        (out / f"{case}-report.md").write_text(run.report_md, encoding="utf-8")
    row = {"case": case, "run_id": run.id, "status": run.status, "verdict": run.verdict,
           "verification": data.get("verification"), "calls": provider.calls, "usage": asdict(provider.usage),
           "comparison": data.get("comparison"),
           "estimated_usd": estimate_cost(provider.usage), "steps": len(run.steps),
           "seconds": round(time.monotonic() - provider.start, 2)}
    print(json.dumps(row, ensure_ascii=False), flush=True)
    return row


async def live(args, out):
    from mo_api.repro.service import ReproService

    source, target = sample(args.source.resolve(), out)
    service = ReproService()
    results = []
    for case in ("micrograd-1", "micrograd-2"):
        results.append(await run_case(service, out, case, source, target))
        save(out / "results.json", results)
    blocked = out / "samples" / "missing-resource"
    blocked.mkdir(exist_ok=True)
    (blocked / "README.md").write_text("Requires local dataset: data/input.txt. Expected output: score=1\n", encoding="utf-8")
    (blocked / "example.py").write_text("from pathlib import Path\nassert Path('data/input.txt').is_file(), 'required local dataset missing'\nprint('score=1')\n", encoding="utf-8")
    results.append(await run_case(service, out, "missing-resource", blocked,
                   {"kind": "readme_example", "description": "运行需要本地数据的示例", "source_ref": "README.md:1",
                    "source_files": ["README.md", "example.py"], "argv": ["python", "example.py"],
                    "metrics": [{"name": "score", "value": 1}]}))
    save(out / "results.json", results)
    for row in results[:2]:
        assert row["status"] == "done" and row["verification"]["target_verified"], row
        rows = row["comparison"]["rows"]
        assert len(rows) == 3 and all(r["within_tol"] and r.get("evidence") for r in rows), row
        assert "示例已验证" in (out / f"{row['case']}-report.md").read_text(encoding="utf-8")
    assert results[2]["verdict"] in ("blocked", "not_reproduced"), results[2]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--source", type=Path)
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--history", action="store_true")
    args = parser.parse_args()
    if not args.history and (not args.live or args.source is None):
        parser.error("provide --live and --source for explicitly authorized model acceptance")
    out = args.output.resolve()
    environment(out)
    asyncio.run(history(out) if args.history else live(args, out))
    if not args.history:
        subprocess.run([sys.executable, "-B", __file__, "--output", str(out), "--history"], check=True)


if __name__ == "__main__":
    main()

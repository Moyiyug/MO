#!/usr/bin/env python3
"""MO kernel vs DeepSeek Harness (dsh, sdk-minimal + fs tools) on identical general-agent tasks.

Both use deepseek-v4-flash, the same one-line system prompt (dsh's own default) and the same
tool surface (bash, read, write, edit; MO also has grep/glob/todo). Each task gets a fresh copy
of a small fixture repo; a deterministic verifier decides success. dsh session-log upload is
disabled via profile patch. Usage: DEEPSEEK_API_KEY=... apps/api/.venv/bin/python evals/kernel/dsh_compare.py --reps 2
"""
from __future__ import annotations

import argparse, asyncio, json, os, shutil, subprocess, sys, textwrap, time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "apps" / "api"))
BENCH = Path("/tmp/dshbench")
DSH_PY = "/tmp/dshvenv/bin/python"
SYSTEM = "You are a helpful software engineer assistant."

FIXTURE = {
    "calc/__init__.py": "",
    "calc/ops.py": textwrap.dedent('''\
        """Arithmetic helpers."""
        DEFAULT_PRECISION = 4

        def add(a, b):
            return a + b

        def mean(xs):
            # BUG: off-by-one in denominator
            return sum(xs) / (len(xs) + 1)

        def clamp(x, lo, hi):
            return max(lo, min(x, hi))
        '''),
    "calc/fmt.py": textwrap.dedent('''\
        from .ops import DEFAULT_PRECISION, add

        def fmt_sum(a, b):
            return f"{add(a, b):.{DEFAULT_PRECISION}f}"
        '''),
    "tests/test_ops.py": textwrap.dedent('''\
        from calc.ops import add, mean, clamp

        def test_add():
            assert add(2, 3) == 5

        def test_mean():
            assert mean([1, 2, 3]) == 2

        def test_clamp():
            assert clamp(5, 0, 3) == 3
        '''),
    "data/log.txt": "".join(f"2026-10-{d:02d} {lvl} job{d % 4}\n" for d in range(1, 29)
                            for lvl in (["ERROR"] if d % 3 == 0 else ["INFO", "WARN"])),
    "README.md": "# calc\nTiny arithmetic package. Run tests with `python -m pytest -q`.\n",
}


def sh(cmd, cwd):
    return subprocess.run(cmd, cwd=cwd, shell=True, capture_output=True, text=True, timeout=120)


def v_qa(ws, ans):  # repo QA
    return "4" in ans and "fmt" in ans.lower()
def v_fix(ws, ans):  # file edit
    return sh(f"{sys.executable} -m pytest -q", ws).returncode == 0 and "len(xs) + 1" not in (ws / "calc/ops.py").read_text()
def v_bash(ws, ans):  # bash counting
    n = sum(1 for l in (ws / "data/log.txt").read_text().splitlines() if " ERROR " in l)
    return str(n) in ans
def v_multi(ws, ans):  # multi-step: rename + new function + test + commit
    ops = (ws / "calc/ops.py").read_text(); fm = (ws / "calc/fmt.py").read_text()
    t = sh(f"{sys.executable} -m pytest -q", ws)
    log = sh("git log --oneline -1", ws).stdout
    return ("def plus(" in ops and "def add(" not in ops and "plus" in fm and "def median(" in ops
            and "median" in "".join(p.read_text() for p in (ws / "tests").glob("*.py"))
            and t.returncode == 0 and "rename" in log.lower())
def v_script(ws, ans):  # write a script that produces JSON
    p = ws / "summarize.py"
    if not p.exists():
        return False
    r = sh(f"{sys.executable} summarize.py data/log.txt", ws)
    try:
        d = json.loads(r.stdout)
    except Exception:
        return False
    lines = (ws / "data/log.txt").read_text().splitlines()
    want = {lv: sum(1 for l in lines if f" {lv} " in l) for lv in ("INFO", "WARN", "ERROR")}
    return all(d.get(k) == v for k, v in want.items())

KERNEL_SRC = ROOT / "apps" / "api" / "mo_api" / "kernel"
BUGGY = {
    "inv/__init__.py": "",
    "inv/stock.py": textwrap.dedent('''\
        class Stock:
            def __init__(self):
                self.items = {}

            def add(self, sku, qty):
                if qty <= 0:
                    raise ValueError("qty must be positive")
                self.items[sku] = qty  # BUG 1: should accumulate

            def remove(self, sku, qty):
                have = self.items.get(sku, 0)
                if qty > have + 1:  # BUG 2: off by one
                    raise ValueError("not enough stock")
                self.items[sku] = have - qty

            def total(self):
                return sum(self.items.keys())  # BUG 3: keys instead of values
        '''),
    "tests/test_stock.py": textwrap.dedent('''\
        import pytest
        from inv.stock import Stock

        def test_accumulate():
            s = Stock(); s.add("a", 2); s.add("a", 3)
            assert s.items["a"] == 5

        def test_remove_too_much():
            s = Stock(); s.add("a", 2)
            with pytest.raises(ValueError):
                s.remove("a", 3)

        def test_total():
            s = Stock(); s.add("a", 2); s.add("b", 5)
            assert s.total() == 7
        '''),
}


def v_gold(*gold):
    return lambda ws, ans: all(g.lower() in ans.lower() for g in gold)
def v_multibug(ws, ans):
    src = (ws / "inv/stock.py").read_text()
    tests_untouched = (ws / "tests/test_stock.py").read_text() == BUGGY["tests/test_stock.py"]
    return tests_untouched and sh(f"{sys.executable} -m pytest -q", ws).returncode == 0 and "keys()" not in src

TASKS = [
    ("kernel_qa_concurrency", "In this repository, how many sub-agents may SubagentManager run concurrently by default? Cite file:line.", v_gold("3"), KERNEL_SRC),
    ("kernel_qa_approval", "In this repository, what is the default timeout in seconds the approval broker waits for a user answer, and which outcome is returned on timeout?", v_gold("300", "unavailable"), KERNEL_SRC),
    ("kernel_qa_bash_timeout", "In this repository, what is timeout_s of the bash tool spec?", v_gold("1900"), KERNEL_SRC),
    ("kernel_qa_price", "In this repository, what is the peak cache-hit price per 1M tokens in FLASH_PRICES?", v_gold("0.006"), KERNEL_SRC),
    ("multi_bug", "tests/test_stock.py fails. Fix every bug in inv/stock.py without editing the tests, and run the tests to confirm.", v_multibug, BUGGY),

    ("repo_qa", "In this repo, what is the value of DEFAULT_PRECISION and which module other than ops.py uses it? Answer briefly.", v_qa, None),
    ("file_edit", "The test suite is failing. Find the bug and fix it in the source (not the tests). Verify by running the tests.", v_fix, None),
    ("bash", "How many lines in data/log.txt contain the level ERROR? Use the shell and give the number.", v_bash, None),
    ("multi_step", "Do all of this: 1) rename function add to plus in calc/ops.py and update every caller and test; "
                   "2) add a function median(xs) to calc/ops.py; 3) add a test for median in tests/test_ops.py; "
                   "4) make sure the full test suite passes after also fixing any existing failures; "
                   "5) git commit all changes with a message starting with 'rename'.", v_multi, None),
    ("script", "Write summarize.py that takes a log file path argument and prints JSON {\"INFO\": n, \"WARN\": n, \"ERROR\": n} "
               "counting lines by level for files like data/log.txt. Run it on data/log.txt to check.", v_script, None),
]


def make_ws(name, src=None):
    ws = BENCH / "ws" / name
    shutil.rmtree(ws, ignore_errors=True)
    if isinstance(src, Path):
        shutil.copytree(src, ws, ignore=shutil.ignore_patterns("__pycache__"))
    else:
        ws.mkdir(parents=True)
    for rel, body in (FIXTURE if src is None else src if isinstance(src, dict) else {}).items():
        (ws / rel).parent.mkdir(parents=True, exist_ok=True); (ws / rel).write_text(body)
    sh("git init -q && git -c user.email=e@x -c user.name=e add -A && git -c user.email=e@x -c user.name=e commit -qm init "
       "&& git config user.email e@x && git config user.name e", ws)
    return ws


def cost(miss, hit, out, prices=(0.30, 0.006, 1.20)):
    return (miss * prices[0] + hit * prices[1] + out * prices[2]) / 1e6


async def run_mo(prompt, ws, thinking):
    from mo_api.adapters.model_gateway.gateway import get_model_gateway
    from mo_api.kernel.hooks import HookBus
    from mo_api.kernel.limits import Limits
    from mo_api.kernel.loop import AgentLoop
    from mo_api.kernel.permissions.setup import configure_session
    from mo_api.kernel.provider import GatewayProvider
    from mo_api.kernel.session.model import AgentSession
    from mo_api.kernel.tools.builtin.bash import BASH_TOOL
    from mo_api.kernel.tools.builtin.files import FILE_TOOLS
    from mo_api.kernel.tools.registry import ToolSet

    bus = HookBus(); ev = []; bus.on("*", ev.append)
    s = AgentSession(system_prompt=SYSTEM, toolset=ToolSet.of((BASH_TOOL, *FILE_TOOLS)), workspace=str(ws))
    await configure_session(s, bus, preset="workspace-write", network="open")
    t0 = time.monotonic()
    r = await AgentLoop(GatewayProvider(get_model_gateway()), s, hooks=bus, thinking=thinking,
                        limits=Limits(max_steps=40, max_cost_usd=0.2)).run(prompt)
    dt = time.monotonic() - t0
    calls = errs = 0
    for e in ev:
        if e.type == "tool/after":
            calls += 1
            content = str((e.payload.get("message") or {}).get("content") or "")
            if content.lstrip().startswith('{"ok": false') or '"ok": false, "error"' in content[:200]:
                errs += 1
    u = r.usage
    miss = u.cache_miss_tokens or max(0, u.prompt_tokens - u.cache_hit_tokens)
    return {"answer": r.text or "", "stop": r.stop, "steps": r.steps, "seconds": round(dt, 1), "tool_calls": calls,
            "tool_errors": errs, "prompt": u.prompt_tokens, "hit": u.cache_hit_tokens, "miss": miss,
            "out": u.completion_tokens, "cost_usd": cost(miss, u.cache_hit_tokens, u.completion_tokens)}


def run_dsh(prompt, ws, sid):
    t0 = time.monotonic()
    p = subprocess.run([DSH_PY, "/tmp/dsh/python/sdk/examples/minimal.py", "--workspace", str(ws), "--dsh-home",
                        str(BENCH / "home"), "--session-id", sid, prompt], capture_output=True, text=True, timeout=900)
    dt = time.monotonic() - t0
    f = next((BENCH / "home" / "sessions").glob(f"*/{sid}/session.v4.jsonl"))
    calls = errs = hit = miss = out = steps = 0; uploads = 0
    for line in f.open():
        d = json.loads(line)
        if d["type"] == "tool/result":
            calls += 1; errs += bool(d["data"]["message"].get("isError"))
        elif d["type"] == "assistant/message":
            steps += 1; u = d["data"].get("usage") or {}
            hit += u.get("cacheReadTokens", 0); miss += u.get("inputTokens", 0); out += u.get("outputTokens", 0)
        elif "delivery-accepted" in d["type"]:
            uploads += 1
    return {"answer": p.stdout, "stop": "final" if p.returncode == 0 else f"rc{p.returncode}", "steps": steps,
            "seconds": round(dt, 1), "tool_calls": calls, "tool_errors": errs, "prompt": hit + miss, "hit": hit,
            "miss": miss, "out": out, "cost_usd": cost(miss, hit, out), "session_log_uploads": uploads}


async def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--reps", type=int, default=2)
    ap.add_argument("--agents", default="mo,mo_thinking,dsh"); ap.add_argument("--tasks", default="")
    a = ap.parse_args()
    rows = []
    stamp = time.strftime("%Y%m%d-%H%M%S")
    for rep in range(a.reps):
        for name, prompt, verify, src in TASKS:
            if a.tasks and name not in a.tasks.split(","):
                continue
            for agent in a.agents.split(","):
                ws = make_ws(f"{agent}-{name}-{rep}", src)
                try:
                    if agent == "dsh":
                        r = await asyncio.to_thread(run_dsh, prompt, ws, f"{stamp}-{name}-{rep}")
                    else:
                        r = await run_mo(prompt, ws, agent == "mo_thinking")
                    r["success"] = bool(verify(ws, r["answer"]))
                except Exception as exc:  # recorded, not hidden
                    r = {"success": False, "error": repr(exc)[:300]}
                r.update(agent=agent, task=name, rep=rep); r["answer"] = (r.get("answer") or "")[:400]
                rows.append(r); print(json.dumps({k: v for k, v in r.items() if k != "answer"}), flush=True)
    d = Path(__file__).parent / "runs" / f"dsh-compare-{stamp}"; d.mkdir(parents=True, exist_ok=True)
    (d / "rows.json").write_text(json.dumps(rows, ensure_ascii=False, indent=1))
    summ = {}
    for agent in a.agents.split(","):
        rs = [r for r in rows if r["agent"] == agent and "error" not in r]
        allr = [r for r in rows if r["agent"] == agent]
        tc = sum(r["tool_calls"] for r in rs) or 1
        summ[agent] = {"n": len(allr), "success": sum(r["success"] for r in allr) / max(1, len(allr)),
                       "tool_call_ok": 1 - sum(r["tool_errors"] for r in rs) / tc,
                       "cache_hit": sum(r["hit"] for r in rs) / max(1, sum(r["prompt"] for r in rs)),
                       "tokens_per_task": sum(r["prompt"] + r["out"] for r in rs) / max(1, len(rs)),
                       "cost_usd_total": sum(r["cost_usd"] for r in rs),
                       "seconds_median": sorted(r["seconds"] for r in rs)[len(rs) // 2] if rs else None,
                       "steps_avg": sum(r["steps"] for r in rs) / max(1, len(rs))}
    (d / "summary.json").write_text(json.dumps(summ, indent=1)); print(json.dumps(summ, indent=1)); print("written", d)


if __name__ == "__main__":
    asyncio.run(main())

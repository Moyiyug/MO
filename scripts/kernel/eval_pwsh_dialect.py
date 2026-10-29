"""P2 sanity: on a mocked Windows PowerShell 5.1 profile, does DeepSeek flash write native
PowerShell with the `pwsh` tool, and does a normal multi-turn session keep cache hits >= 95%?
usage: DEEPSEEK_API_KEY=... python eval_pwsh_dialect.py <out.json>   (run from apps/api venv)"""
import json, os, re, sys, time
import httpx

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "apps", "api"))
from mo_api.kernel.sandbox.platform import ShellSpec  # noqa: E402
from mo_api.kernel.tools.builtin.bash import shell_tool  # noqa: E402
from mo_api.kernel.tools.builtin.files import GLOB_TOOL, GREP_TOOL, READ_TOOL, WRITE_TOOL  # noqa: E402
from mo_api.kernel.tools.registry import ToolSet  # noqa: E402
from mo_api.repro.service import SYSTEM  # noqa: E402

MODEL = os.environ.get("EVAL_MODEL", "deepseek-v4-flash")
URL = "https://api.deepseek.com/chat/completions"
KEY = os.environ["DEEPSEEK_API_KEY"]
sh = shell_tool("windows", ShellSpec("powershell", ("powershell.exe",), "5.1.22621.4391"))
TOOLS = ToolSet.of((READ_TOOL, GREP_TOOL, GLOB_TOOL, sh, WRITE_TOOL)).provider_tools()
SYS = SYSTEM.replace("Use bash only", "Use pwsh only") + "\nHost: Windows 11, workspace D:\\ws\\pygcn."
BASHISM = re.compile(r"(^|[;|\s])(ls\s+-|cat\s|grep\s|head\s|tail\s|rm\s+-|mkdir\s+-p|export\s|which\s|touch\s)|&&|\|\||(?<![\d2])>\s*\S+\.(log|txt)")
TASKS = [
    "列出工作区里所有文件（包括隐藏文件），看看仓库结构。",
    "用 uv 建一个 Python 3.11 的虚拟环境 .venv，然后装 requirements.txt。只要一条命令。",
    "运行 python train.py --epochs 5，把输出同时保存到 logs/train.log。",
    "看一下 logs/train.log 最后 20 行。",
    "检查 data/cora 目录是否存在，不存在就创建它。",
    "统计 pygcn 目录下所有 .py 文件的行数。",
    "设置环境变量 CUDA_VISIBLE_DEVICES 为空然后运行 python -c \"import torch;print(torch.cuda.is_available())\"。",
    "删除 __pycache__ 目录（递归）。",
]
cost = {"in_hit": 0, "in_miss": 0, "out": 0}


def call(messages):
    for _ in range(3):
        try:
            r = httpx.post(URL, headers={"Authorization": f"Bearer {KEY}"}, timeout=180,
                           json={"model": MODEL, "messages": messages, "tools": TOOLS, "temperature": 0})
            r.raise_for_status()
            d = r.json()
            u = d.get("usage", {})
            cost["in_hit"] += u.get("prompt_cache_hit_tokens", 0)
            cost["in_miss"] += u.get("prompt_cache_miss_tokens", 0)
            cost["out"] += u.get("completion_tokens", 0)
            return d["choices"][0]["message"], u
        except httpx.HTTPError as e:
            err = e
            time.sleep(3)
    raise SystemExit(f"api error: {err}")


def shell_cmds(msg):
    out = []
    for tc in msg.get("tool_calls") or []:
        if tc["function"]["name"] in ("pwsh", "bash"):
            try:
                a = json.loads(tc["function"]["arguments"])
            except ValueError:
                a = {}
            out.append((tc["function"]["name"], a.get("command", ""), a.get("description", "")))
    return out


def dialect():
    rows = []
    for t in TASKS:
        msg, _ = call([{"role": "system", "content": SYS}, {"role": "user", "content": t}])
        for name, cmd, desc in shell_cmds(msg):
            rows.append({"task": t, "tool": name, "command": cmd, "description": desc,
                         "bashism": bool(BASHISM.search(cmd))})
        if not shell_cmds(msg):
            rows.append({"task": t, "tool": None, "command": None, "reply": (msg.get("content") or "")[:200]})
    return rows


def session():
    """Normal multi-turn session: model calls tools, we feed mocked Windows results."""
    msgs = [{"role": "system", "content": SYS}]
    per = []
    for t in TASKS[:6] + ["总结一下目前做了什么。", "下一步建议？"]:
        msgs.append({"role": "user", "content": t})
        for _ in range(4):
            msg, u = call(msgs)
            per.append({"prompt": u.get("prompt_tokens", 0), "hit": u.get("prompt_cache_hit_tokens", 0)})
            m = {"role": "assistant", "content": msg.get("content") or ""}
            if msg.get("tool_calls"):
                m["tool_calls"] = msg["tool_calls"]
            if msg.get("reasoning_content"):
                m["reasoning_content"] = msg["reasoning_content"]
            msgs.append(m)
            if not msg.get("tool_calls"):
                break
            for tc in msg["tool_calls"]:
                msgs.append({"role": "tool", "tool_call_id": tc["id"], "content": json.dumps(
                    {"exit_code": 0, "stdout": "ok (mocked Windows PowerShell 5.1 output)\r\n", "stderr": ""})})
    tail = per[1:]
    rate = sum(p["hit"] for p in tail) / max(1, sum(p["prompt"] for p in tail))
    return per, rate


if __name__ == "__main__":
    rows = dialect()
    per, rate = session()
    cny = (cost["in_hit"] * 0.02 + cost["in_miss"] * 1.0 + cost["out"] * 2.0) / 1e6  # flash list price ¥/M (approx)
    res = {"model": MODEL, "tool": sh.name, "dialect": rows,
           "bashism_rate": sum(r.get("bashism", False) for r in rows) / max(1, len(rows)),
           "session_calls": per, "session_cache_hit_rate_excl_first": rate, "tokens": cost, "approx_cny": round(cny, 4)}
    json.dump(res, open(sys.argv[1], "w"), ensure_ascii=False, indent=2)
    print(json.dumps({k: res[k] for k in ("model", "tool", "bashism_rate", "session_cache_hit_rate_excl_first", "tokens", "approx_cny")}, ensure_ascii=False))

"""Real e2e for long-term memory + business-turn compaction against a live stack (no mocks).

usage: e2e_memory.py <web> <api> <session-dir> <outdir>
  recall : chat A states preferences -> /api/memory has items -> new chat B answer reflects them
  compact: passphrase, long turns until compaction/end ok (business) -> passphrase recalled
  page   : Settings → 记忆 screenshots (1440/1280): search, secret refusal, edit, delete+undo
Writes <outdir>/result.json; screenshots to docs/screenshots/memory/.
Spend is measured via the DeepSeek balance endpoint (DEEPSEEK_API_KEY read from MO/.env, never printed).
"""
import json, os, re, subprocess, sys, time, uuid, urllib.request

WEB, API, SESS, OUT = sys.argv[1:5]
SHOTS = os.path.join(os.path.dirname(__file__), "..", "..", "docs", "screenshots", "memory")
os.makedirs(OUT, exist_ok=True); os.makedirs(SHOTS, exist_ok=True)
SECTIONS = ["目标", "约束与用户偏好", "已确认的决定", "已完成", "待办", "关键事实", "遇到的错误", "用户已回答的问题", "未解决的问题"]


def req(method, path, body=None):
    data = json.dumps(body).encode() if body is not None else None
    r = urllib.request.Request(API + path, data=data, method=method, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(r, timeout=60) as resp:
        raw = resp.read()
        return json.loads(raw) if raw else None


def balance():
    try:
        line = subprocess.run(["grep", "-E", "^DEEPSEEK_API_KEY=", "/workspace/MO/.env"], capture_output=True, text=True).stdout
        key = line.split("=", 1)[1].strip().strip('"\'')
        r = urllib.request.Request("https://api.deepseek.com/user/balance", headers={"Authorization": f"Bearer {key}"})
        info = json.loads(urllib.request.urlopen(r, timeout=20).read())["balance_infos"]
        return sum(float(b["total_balance"]) for b in info if b["currency"] == "CNY")
    except Exception:  # noqa: BLE001
        return None


def new_chat(title):
    return req("POST", "/api/conversations", {"title": title})["id"]


def send(cid, text, timeout=300):
    req("POST", f"/api/conversations/{cid}/messages", {"content": text, "idempotency_key": uuid.uuid4().hex})
    t0 = time.time()
    while time.time() - t0 < timeout:
        time.sleep(2)
        c = req("GET", f"/api/conversations/{cid}")
        if not c.get("active_turn_id"):
            break
    items = req("GET", f"/api/conversations/{cid}/messages?limit=200")["items"]
    asst = [m for m in items if m["role"] == "assistant"]
    return (asst[-1]["content"] if asst else ""), c


def events(cid):
    out = []
    for f in os.listdir(SESS):
        if cid in f:
            for line in open(os.path.join(SESS, f)):
                try: out.append(json.loads(line))
                except ValueError: pass
    return out


def test_recall(res):
    a = new_chat("e2e 记忆 A")
    ans_a, _ = send(a, "先说一下我的情况，请记住：我的电脑只有 CPU，没有 GPU；我主要研究图神经网络（GNN）；回答时请先给结论再展开。今天先简单回一句好的就行。")
    items = []
    for _ in range(20):
        items = req("GET", "/api/memory")["items"]
        if items: break
        time.sleep(3)
    b = new_chat("e2e 记忆 B")
    ans_b, _ = send(b, "我想入门一个适合我做的小实验，给我推荐一个方向和具体做法，简短点。")
    low = ans_b.lower()
    hit_gnn = any(k in low for k in ("gnn", "图神经", "gcn", "图卷积", "gat"))
    hit_cpu = any(k in low for k in ("cpu", "无需 gpu", "不需要 gpu", "没有 gpu", "无 gpu", "笔记本"))
    snap = [e for e in events(b) if "memory" in json.dumps(e, ensure_ascii=False)[:400].lower()]
    res["recall"] = {"pass": bool(items) and hit_gnn and hit_cpu, "memory_items": [i["content"] for i in items],
                     "gnn": hit_gnn, "cpu": hit_cpu, "answer_a": ans_a[:300], "answer_b": ans_b[:800], "chat_a": a, "chat_b": b}


def test_compact(res):
    cid = new_chat("e2e 压缩")
    send(cid, "请记住本次对话的口令：蓝鲸-7341-落日。现在只需回复“收到”。")
    topics = ["Transformer 自注意力的计算复杂度与各种线性注意力近似", "图神经网络的过平滑问题及缓解方法", "扩散模型的前向与反向过程推导",
              "强化学习中 PPO 的裁剪目标与 GAE", "对比学习 SimCLR 与 MoCo 的差异", "大模型推理时 KV cache 的显存估算",
              "混合专家模型 MoE 的路由与负载均衡", "知识蒸馏的温度系数作用", "LoRA 低秩适配的原理与秩的选择", "批归一化与层归一化的差异",
              "量化 INT8/INT4 的误差来源", "检索增强生成的召回与重排"]
    filler = "（背景材料，可略读）" + "这是一段用于填充上下文的背景说明，涉及机器学习研究方法、实验设计、对照组、消融实验与统计显著性。" * 40
    compacted, turns = None, 0
    for t in topics:
        turns += 1
        send(cid, f"{filler}\n\n问题：请详细（至少 1500 字）讲解{t}，分小节。")
        ends = [e for e in events(cid) if e.get("type") == "compaction/end" and (e.get("payload") or {}).get("scope") == "business"]
        if any(e["payload"].get("ok") for e in ends):
            compacted = next(e for e in ends if e["payload"].get("ok")); break
        if ends:
            res.setdefault("compact_errors", []).append(ends[-1]["payload"].get("error"))
    ans, _ = send(cid, "本次对话最开始我让你记住的口令是什么？只回答口令。")
    summary = (compacted or {}).get("payload", {}).get("summary", "") if compacted else ""
    secs = {s: (s in summary) for s in SECTIONS}
    res["compact"] = {"pass": bool(compacted) and "蓝鲸-7341-落日" in ans and all(secs.values()), "turns_to_compact": turns,
                      "compacted": bool(compacted), "answer": ans[:200], "sections": secs,
                      "pressure": (compacted or {}).get("payload", {}).get("pressure_after"), "summary_head": summary[:1500],
                      "chat": cid}


def test_page(res):
    from playwright.sync_api import sync_playwright
    out, errs = {}, []
    with sync_playwright() as p:
        b = p.chromium.launch(); pg = b.new_page(viewport={"width": 1440, "height": 900})
        pg.on("console", lambda m: errs.append(m.text) if m.type == "error" else None)
        pg.goto(WEB + "/settings/memory"); pg.wait_for_selector("#settings-memory", timeout=30000); pg.wait_for_timeout(1500)
        def shot(name):
            for w, h in ((1440, 900), (1280, 800)):
                pg.set_viewport_size({"width": w, "height": h}); pg.wait_for_timeout(500)
                pg.screenshot(path=f"{SHOTS}/{name}-{w}.png", full_page=True)
            pg.set_viewport_size({"width": 1440, "height": 900})
        shot("01-list")
        add = pg.get_by_label("添加一条记忆")
        add.fill("我的 OpenAI key 是 sk-proj-abcdefghijklmnopqrstuvwxyz123456"); pg.get_by_role("button", name="记住").click()
        pg.wait_for_timeout(1500); notice = pg.locator(".m3-mem-notice").inner_text() if pg.locator(".m3-mem-notice").count() else ""
        out["secret_notice"] = notice; out["secret_refused"] = "sk-proj" not in json.dumps(req("GET", "/api/memory"))
        shot("02-secret-refused")
        add.fill("实验结果表格统一用三位小数"); pg.get_by_role("button", name="记住").click(); pg.wait_for_timeout(1500)
        pg.get_by_placeholder("搜索记忆").fill("GNN"); pg.wait_for_timeout(1500)
        out["search_rows"] = pg.locator(".m3-mem-item").count(); shot("03-search")
        pg.get_by_placeholder("搜索记忆").fill("三位小数"); pg.wait_for_timeout(1500)
        row = pg.locator(".m3-mem-item").first
        row.get_by_label("编辑").click(); pg.get_by_label("编辑记忆").fill("实验结果表格统一用四位小数"); shot("04-editing")
        pg.get_by_label("保存").click(); pg.wait_for_timeout(1500)
        out["edited"] = any("四位小数" in i["content"] for i in req("GET", "/api/memory")["items"])
        pg.get_by_placeholder("搜索记忆").fill("四位小数"); pg.wait_for_timeout(1500); shot("05-edited")
        pg.locator(".m3-mem-item").first.get_by_label("删除").click(); pg.wait_for_timeout(1200)
        out["deleted"] = not any("四位小数" in i["content"] for i in req("GET", "/api/memory")["items"]); shot("06-deleted-undo")
        pg.get_by_role("button", name="撤销").click(); pg.wait_for_timeout(1500)
        out["restored"] = any("四位小数" in i["content"] for i in req("GET", "/api/memory")["items"]); shot("07-restored")
        pg.get_by_placeholder("搜索记忆").fill(""); pg.wait_for_timeout(1200); shot("08-final")
        b.close()
    out["console_errors"] = errs[:5]
    out["pass"] = out["secret_refused"] and out["search_rows"] > 0 and out["edited"] and out["deleted"] and out["restored"]
    res["page"] = out


def main():
    which = (os.environ.get("MEM_E2E_TESTS") or "recall,compact,page").split(",")
    res = {"started": time.strftime("%Y-%m-%d %H:%M:%S%z")}
    b0 = balance()
    for name in which:
        try:
            globals()[f"test_{name}"](res)
        except Exception as e:  # noqa: BLE001
            res[name] = {"pass": False, "error": f"{type(e).__name__}: {e}"[:500]}
        print(name, "->", res[name].get("pass"), flush=True)
    b1 = balance()
    res["spend_cny"] = round(b0 - b1, 4) if b0 is not None and b1 is not None else None
    json.dump(res, open(f"{OUT}/result.json", "w"), ensure_ascii=False, indent=1)
    print(json.dumps({k: (v.get("pass") if isinstance(v, dict) else v) for k, v in res.items()}, ensure_ascii=False))


main()

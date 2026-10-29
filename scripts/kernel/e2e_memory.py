"""Real e2e for long-term memory + business-turn compaction against a live stack (no mocks).

usage: e2e_memory.py <web> <api> <session-dir> <outdir>
  recall : chat A states preferences -> /api/memory has items -> new chat B answer reflects them
  compact: passphrase, long turns until compaction/end ok (business) -> passphrase recalled
  page   : Settings → 记忆 screenshots (1440/1280): search, secret refusal, edit, delete+undo
  gaps   : in the real chat UI — global-memory proposal card (记住/不用), "已记住 · 撤销" chip revert,
           mid-conversation refresh (delta block on the next turn, prefix cache kept), manual /compact
           from the composer + 查看摘要 divider, answer after compaction; auto-compaction divider too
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
    items, proposed = [], []
    for _ in range(20):
        # global (user-scope) memories now wait for the user's 记住 — accept them like the chat card would
        proposed = [m for m in mem_events(a)["memories"] if m["status"] == "proposed"]
        if proposed: break
        time.sleep(3)
    for m in proposed:
        req("POST", f"/api/memory/{m['id']}/confirm", {})
    items = req("GET", "/api/memory")["items"]
    b = new_chat("e2e 记忆 B")
    ans_b, _ = send(b, "我想入门一个适合我做的小实验，给我推荐一个方向和具体做法，简短点。")
    low = ans_b.lower()
    hit_gnn = any(k in low for k in ("gnn", "图神经", "gcn", "图卷积", "gat"))
    hit_cpu = any(k in low for k in ("cpu", "无需 gpu", "不需要 gpu", "没有 gpu", "无 gpu", "笔记本"))
    snap = [e for e in events(b) if "memory" in json.dumps(e, ensure_ascii=False)[:400].lower()]
    res["recall"] = {"pass": bool(items) and hit_gnn and hit_cpu, "memory_items": [i["content"] for i in items], "confirmed_proposals": len(proposed),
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


def wait_idle(cid, n_asst, timeout=400):
    t0 = time.time()
    while time.time() - t0 < timeout:
        time.sleep(2)
        c = req("GET", f"/api/conversations/{cid}")
        items = req("GET", f"/api/conversations/{cid}/messages?limit=200")["items"]
        asst = [m for m in items if m["role"] == "assistant" and m["content"].strip()]
        if not c.get("active_turn_id") and len(asst) > n_asst:
            return asst[-1]["content"]
    return ""


def n_assistant(cid):
    return len([m for m in req("GET", f"/api/conversations/{cid}/messages?limit=200")["items"]
                if m["role"] == "assistant" and m["content"].strip()])


def mem_events(cid):
    return req("GET", f"/api/conversations/{cid}/memory-events")


def cache_rows():
    path = os.path.join(os.path.dirname(SESS), "cache.jsonl")
    try:
        return [json.loads(l) for l in open(path) if l.strip()]
    except OSError:
        return []


def test_gaps(res):
    from playwright.sync_api import sync_playwright
    out, errs = {"steps": {}}, []
    st = out["steps"]
    cid = new_chat("e2e 记忆补全")
    out["chat"] = cid
    with sync_playwright() as p:
        b = p.chromium.launch(); pg = b.new_page(viewport={"width": 1440, "height": 900})
        pg.on("console", lambda m: errs.append(m.text) if m.type == "error" else None)

        def shot(name, full=False):
            for w, h in ((1440, 900), (1280, 800)):
                pg.set_viewport_size({"width": w, "height": h}); pg.wait_for_timeout(600)
                pg.screenshot(path=f"{SHOTS}/{name}-{w}.png", full_page=full)
            pg.set_viewport_size({"width": 1440, "height": 900})

        def type_send(text):
            box = pg.get_by_role("textbox", name="发送给 Agent")
            box.click(); box.fill(text); box.press("Enter")

        def scroll_to(sel):
            try:
                pg.locator(sel).first.scroll_into_view_if_needed(timeout=5000)
            except Exception:  # noqa: BLE001
                pass

        pg.goto(f"{WEB}/agent/{cid}"); pg.get_by_role("textbox", name="发送给 Agent").wait_for(timeout=30000)
        # 1) proposals (user scope asks first) + project-scope automatic
        type_send("先介绍一下我的情况，请长期记住：我的笔记本电脑内存只有 16GB；我写图模型代码只用 PyTorch Geometric，不用 DGL；"
                  "回答里的代码注释请用英文。这个笔记本对应的项目数据集放在 data/cora 目录。"
                  "另外本次对话口令是：青松-2048-晨雾。今天先简单回一句“好的”就行。")
        a1 = wait_idle(cid, 0)
        ev = {}
        for _ in range(30):
            ev = mem_events(cid)
            if ev["memories"]:
                break
            time.sleep(3)
        mems = ev.get("memories") or []
        proposed = [m for m in mems if m["status"] == "proposed"]
        auto = [m for m in mems if m["status"] == "active"]
        st["extracted"] = [{"op": m["op"], "scope": m["scope"], "status": m["status"], "content": m["content"]} for m in mems]
        st["no_ephemeral"] = not [m for m in mems if "青松" in m["content"] or "口令" in m["content"]]
        ram = [m for m in mems if "16" in m["content"] and ("内存" in m["content"] or "GB" in m["content"])]
        st["laptop_is_user_scope"] = bool(ram) and all(m["scope"] == "user" for m in ram)
        pg.wait_for_selector(".mo-mem-chips", timeout=30000); scroll_to(".mo-mem-chips")
        shot("10-chat-proposals")
        st["proposal_card_ui"] = pg.locator(".mo-mem-propose").count()
        st["chip_ui"] = pg.locator(".mo-mem-chip").count()
        st["global_not_active_before_confirm"] = all(
            m["id"] not in {i["id"] for i in req("GET", "/api/memory")["items"]} for m in proposed)
        # (facts differ from test_recall's so dedupe against its confirmed memories can't hide the cards)
        # confirm the PyG one (or the first), reject one other; turn 2 asks about the confirmed one
        cpu = next((m for m in proposed if "Geometric" in m["content"] or "PyG" in m["content"]), proposed[0] if proposed else None)
        if cpu:
            card = pg.locator(".mo-mem-propose", has_text=cpu["content"][:12]).first
            card.get_by_role("button", name="记住").click(); pg.wait_for_timeout(2500)
            st["confirmed"] = any(i["id"] == cpu["id"] for i in req("GET", "/api/memory")["items"])
        rej = next((m for m in proposed if cpu and m["id"] != cpu["id"] and "注释" not in m["content"]), None) \
            or next((m for m in proposed if cpu and m["id"] != cpu["id"]), None)
        if rej:
            pg.locator(".mo-mem-propose", has_text=rej["content"][:12]).first.get_by_role("button", name="不用").click()
            pg.wait_for_timeout(2500)
            st["rejected"] = next(m for m in mem_events(cid)["memories"] if m["id"] == rej["id"])["status"] == "rejected"
        # confirm remaining proposals so the delta has content, keep one to revert
        for m in [m for m in proposed if m["id"] not in {getattr(cpu, "get", lambda k: None)("id"), rej and rej["id"]}]:
            loc = pg.locator(".mo-mem-propose", has_text=m["content"][:12])
            if loc.count():
                loc.first.get_by_role("button", name="记住").click(); pg.wait_for_timeout(2000)
        pg.wait_for_timeout(2000); scroll_to(".mo-mem-chips"); shot("11-chat-confirmed")
        # 2) 已记住 · 撤销 on an automatic/confirmed chip that is not the CPU one
        target = next((m for m in mem_events(cid)["memories"] if m["status"] == "active" and (not cpu or m["id"] != cpu["id"])), None)
        if target:
            pg.get_by_role("button", name=f"撤销：{target['content']}").click(); pg.wait_for_timeout(2500)
            st["reverted"] = next(m for m in mem_events(cid)["memories"] if m["id"] == target["id"])["status"] == "deleted"
            st["reverted_gone_from_memory"] = all(i["id"] != target["id"] for i in req("GET", "/api/memory")["items"])
            scroll_to(".mo-mem-chips"); shot("12-chat-reverted")
        # 3) mid-conversation refresh: next turn sees the confirmed memory via the delta block
        n = n_assistant(cid)
        c0 = len(cache_rows())
        t_turn2 = time.time()
        type_send("问一下：我写图模型代码用哪个库？一句话回答，并说明你是从哪里知道的。")
        a2 = wait_idle(cid, n)
        pg.wait_for_timeout(8000)  # let the post-turn extractor finish
        vetoed = [x["content"] for x in (target, rej) if x]
        st["no_repropose_after_veto"] = not [m for m in mem_events(cid)["memories"]
                                             if m["status"] in ("proposed", "active") and m["content"] in vetoed]
        trace = ""
        tdir = os.path.join(os.path.dirname(SESS), "prompt-trace")
        for root, _, files in os.walk(tdir):
            for f in files:
                try:
                    txt = open(os.path.join(root, f), encoding="utf-8", errors="ignore").read()
                except OSError:
                    continue
                # trace files carry no conversation id: scope by mtime to this turn
                if "[记忆更新]" in txt and os.path.getmtime(os.path.join(root, f)) >= t_turn2:
                    trace = txt
        allrows = cache_rows()
        rows = allrows[c0:]
        main = [r for r in rows if (r.get("fp") or {}).get("n_tools")]
        prevmain = [r for r in allrows[:c0] if (r.get("fp") or {}).get("n_tools")]
        # prefix reuse: cached tokens of the first main call vs the previous turn's whole prompt
        # (DeepSeek caches in 64/128-token units, so ~0.97+ means the old prefix was untouched)
        prefix_reuse = (round(int(main[0].get("prompt_cache_hit_tokens") or 0) / int(prevmain[-1].get("prompt_tokens") or 1), 3)
                        if main and prevmain else None)
        mh = sum(int(r.get("prompt_cache_hit_tokens") or 0) for r in main)
        mt = sum(int(r.get("prompt_tokens") or 0) for r in main)
        hit = sum(int(r.get("cache_hit") or r.get("prompt_cache_hit_tokens") or 0) for r in rows)
        miss = sum(int(r.get("cache_miss") or r.get("prompt_cache_miss_tokens") or 0) for r in rows)
        st["delta"] = {"answer": a2[:300], "says_pyg": "Geometric" in a2 or "PyG" in a2,
                       "delta_in_prompt": bool(trace), "turn2_cache_hit_rate": round(hit / (hit + miss), 3) if hit + miss else None,
                       "main_agent_hit_rate": round(mh / mt, 3) if mt else None,
                       "prefix_reuse_vs_prev_turn": prefix_reuse, "rows": len(rows)}
        shot("13-chat-delta-answer")
        # 4) manual /compact from the composer
        type_send("/compact")
        pg.wait_for_selector(".mo-compact-divider", timeout=240000)
        pg.wait_for_timeout(1500)
        evc = mem_events(cid)["compactions"]
        st["manual_compact"] = {"count": len(evc), "manual": bool(evc and evc[-1]["manual"]),
                                "sections": {s_: s_ in (evc[-1]["summary"] if evc else "") for s_ in SECTIONS},
                                "status_text": pg.locator(".mo-mem-status").inner_text() if pg.locator(".mo-mem-status").count() else ""}
        scroll_to(".mo-compact-divider"); shot("14-compact-divider")
        pg.locator(".mo-compact-pill").first.click(); pg.wait_for_timeout(800)
        scroll_to(".mo-compact-summary"); shot("15-compact-summary")
        st["summary_ui_visible"] = pg.locator(".mo-compact-summary").count() > 0
        pg.locator(".mo-compact-pill").first.click()
        # 5) menu entry exists
        pg.get_by_role("button", name="对话设置").first.click(); pg.wait_for_timeout(500)
        st["menu_entry"] = pg.get_by_text("压缩对话上下文（/compact）").count() > 0
        shot("16-menu-compact"); pg.keyboard.press("Escape")
        # 6) after compaction the model still knows the passphrase (from the summary)
        n = n_assistant(cid)
        type_send("本次对话最开始我给的口令是什么？只回答口令。")
        a3 = wait_idle(cid, n)
        st["after_compact_answer"] = a3[:200]
        st["after_compact_ok"] = "青松-2048-晨雾" in a3
        shot("17-after-compact")
        # 7) auto-compaction divider on the compact-test chat, if present
        auto_chat = (res.get("compact") or {}).get("chat")
        if auto_chat:
            pg.goto(f"{WEB}/agent/{auto_chat}"); pg.wait_for_timeout(4000)
            if pg.locator(".mo-compact-divider").count():
                scroll_to(".mo-compact-divider"); pg.locator(".mo-compact-pill").first.click(); pg.wait_for_timeout(800)
                shot("18-auto-compact-summary")
                st["auto_divider_ui"] = True
            else:
                st["auto_divider_ui"] = False
        b.close()
    out["answer_1"] = a1[:200]
    out["console_errors"] = [e for e in errs if "422" not in e][:8]
    d = st.get("delta") or {}
    mc = st.get("manual_compact") or {}
    out["checks"] = {
        "proposal_card": st.get("proposal_card_ui", 0) > 0 and st.get("global_not_active_before_confirm", False),
        "confirm": st.get("confirmed", False), "reject": st.get("rejected", False),
        "chip_revert": st.get("reverted", False) and st.get("reverted_gone_from_memory", False),
        "no_ephemeral": st.get("no_ephemeral", False), "laptop_user_scope": st.get("laptop_is_user_scope", False),
        "no_repropose": st.get("no_repropose_after_veto", False),
        "delta_refresh": d.get("delta_in_prompt", False) and d.get("says_pyg", False),
        "manual_compact": mc.get("manual", False) and all((mc.get("sections") or {}).values()),
        "summary_ui": st.get("summary_ui_visible", False), "menu": st.get("menu_entry", False),
        "after_compact": st.get("after_compact_ok", False),
    }
    out["pass"] = all(out["checks"].values())
    res["gaps"] = out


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


if __name__ == "__main__":
    main()

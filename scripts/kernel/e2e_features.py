"""Real-frontend feature suite (headless Playwright). Usage: e2e_features.py <web> <api> <label> <outdir>"""
import json, sys, time, traceback, urllib.request, os
from playwright.sync_api import sync_playwright
WEB, API, LABEL, OUT = sys.argv[1:5]
ONLY = set(sys.argv[5].split(",")) if len(sys.argv) > 5 else None
os.makedirs(OUT, exist_ok=True)
SRC = """# tinyq 队列库\n\ntinyq 是一个最小任务队列。`Queue.put(job)` 把任务写入内存列表；`Worker.run()` 循环调用 `queue.get()`，\n失败时按指数退避重试，最多 3 次（`MAX_RETRY = 3`），超过后写入死信队列 `dead_letters`。\n`Scheduler.tick()` 每秒检查延迟任务，到期后调用 `put`。"""
results, ctx = [], {}

def api(method, path, body=None):
    req = urllib.request.Request(API + path, method=method, data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.loads(r.read() or b"null")

def run(pg, name, fn):
    if ONLY and name not in ONLY: return
    errs_before, bad_before = len(ctx["console"]), len(ctx["bad"])
    t = time.time(); ok, note = True, ""
    try: note = fn(pg) or ""
    except Exception as e:
        ok, note = False, f"{type(e).__name__}: {str(e).splitlines()[0][:200]}"
        pg.screenshot(path=f"{OUT}/{name}-fail.png")
    cons = ctx["console"][errs_before:]; bad = ctx["bad"][bad_before:]
    if any(x.startswith("5") for x in bad): ok = False
    results.append({"feature": name, "t0": round(t, 2), "t1": round(time.time(), 2), "ok": ok, "secs": round(time.time() - t, 1), "note": note,
                    "console_errors": cons[:5], "http_5xx": bad[:5]})
    print(("PASS" if ok else "FAIL"), name, note, bad[:2], cons[:2], flush=True)

def visible(pg, loc, timeout=15000):
    pg.locator(loc).first.wait_for(state="visible", timeout=timeout)

def nav(pg):
    seen = []
    for path, want in [("/", "/agent"), ("/history", "/tasks"), ("/tasks", None), ("/proposals", None), ("/proposals/history", None), ("/welcome", None), ("/settings", None)]:
        pg.goto(WEB + path); pg.wait_for_load_state("load"); pg.wait_for_timeout(800)
        if want: assert want in pg.url, f"{path}->{pg.url}"
        assert "出错" not in pg.locator("body").inner_text()[:3000], f"error text on {path}"
        seen.append(path)
    return f"{len(seen)} routes"

def settings(pg):
    pg.goto(WEB + "/settings"); pg.wait_for_load_state("load"); pg.wait_for_timeout(800)
    links = [a.get_attribute("href") for a in pg.locator("a[href^='/settings/']").all()]
    links = sorted(set(l for l in links if l))
    for l in links:
        pg.goto(WEB + l); pg.wait_for_load_state("load"); pg.wait_for_timeout(800); pg.wait_for_timeout(300)
    return f"{len(links)} sections"

def nb_create(pg):
    pg.goto(WEB + "/agent/new"); pg.wait_for_url(lambda u: "/agent/" in u and not u.endswith("/new"), timeout=20000)
    ctx["nb"] = pg.url; visible(pg, "text=添加来源"); return pg.url.rsplit("/", 1)[-1]

def nb_source(pg):
    pg.goto(ctx["nb"]); pg.get_by_role("button", name="添加来源").first.click()
    pg.get_by_role("button", name="粘贴文本").first.click()
    pg.get_by_label("标题（可选）").fill("tinyq README"); pg.get_by_role("textbox", name="粘贴文本").fill(SRC)
    pg.get_by_role("button", name="添加文本").click()
    pg.get_by_text("tinyq README").first.wait_for(timeout=30000); pg.wait_for_timeout(1500)

def nb_chat(pg):
    pg.goto(ctx["nb"]); box = pg.get_by_placeholder("发送给 Agent").first
    if not box.count(): box = pg.get_by_label("发送给 Agent").first
    box.fill("tinyq 失败重试最多几次？超过后去哪里？"); pg.get_by_role("button", name="发送消息").click()
    pg.wait_for_function("() => /dead_letters|死信/.test(document.body.innerText.split('失败重试最多几次')[1]||'')", timeout=120000)
    pg.wait_for_timeout(1500); body = pg.locator("body").inner_text()
    pg.screenshot(path=f"{OUT}/nb_chat.png"); return "cited" if "[S" in body or "S1" in body else "answered(no visible cite)"

def nb_chat2(pg):
    pg.goto(ctx["nb"]); n0 = pg.locator(".mo-msg-actions").count()
    for q in ["Scheduler.tick 多久检查一次？", "用一句话总结 tinyq 的三个组件。"]:
        box = pg.get_by_placeholder("发送给 Agent").first
        if not box.count(): box = pg.get_by_label("发送给 Agent").first
        box.fill(q); pg.get_by_role("button", name="发送消息").click()
        n0 += 1; pg.wait_for_function(f"() => document.querySelectorAll('.mo-msg-actions').length >= {n0}", timeout=120000)
        pg.wait_for_timeout(1500)
    return f"turns={n0}"

def nb_studio(pg):
    pg.goto(ctx["nb"]); pg.get_by_role("button", name="术语卡片").first.click()
    pg.get_by_text("术语卡片 · ", exact=False).first.wait_for(timeout=180000)
    pg.wait_for_timeout(1500); warn = pg.locator(".mo-studio-warn").count()
    pg.get_by_text("术语卡片 · ", exact=False).first.click(); pg.wait_for_timeout(1500)
    body = pg.locator("body").inner_text(); pg.screenshot(path=f"{OUT}/nb_studio.png")
    assert any(k in body for k in ("MAX_RETRY", "dead_letters", "Worker", "退避")), "note lacks source terms"
    return f"note ok, quality_warning={warn}"

def nb_guided(pg):
    pg.goto(ctx["nb"]); pg.get_by_role("tab", name="引导学习").or_(pg.get_by_role("radio", name="引导学习")).or_(pg.get_by_role("button", name="引导学习")).first.click()
    pg.locator(".mo-guided-cta").click()
    start = pg.get_by_role("button", name="开始第 1 步")
    start.wait_for(timeout=180000); pg.screenshot(path=f"{OUT}/nb_guided_route.png"); start.click()
    pg.locator(".mo-guided-lesson:not(.is-loading)").first.wait_for(timeout=180000)
    pg.wait_for_timeout(1000); pg.screenshot(path=f"{OUT}/nb_guided.png")
    return f"rail steps={pg.locator('.mo-guided-rail li').count()}"

def proposal(pg):
    pg.goto(WEB + "/proposals"); pg.get_by_placeholder("例如", exact=False).first.fill("小模型靠检索能否追上大模型的问答效果")
    q = pg.get_by_text("快速").first
    if q.count(): q.click()
    pg.get_by_role("button", name="开始开题").click()
    pg.wait_for_function("() => !/正在|生成中/.test(document.body.innerText) && /问题|知识|缺口|方向|选题/.test(document.body.innerText) && location.pathname.length>11", timeout=240000)
    pg.get_by_text("先帮我理清起点").first.click()
    pg.locator(".mo-msg-actions").first.wait_for(timeout=180000)
    pg.wait_for_timeout(2000)
    for i in range(2):  # two more turns for steady-state cache measurement
        n = pg.locator(".mo-msg-actions").count()
        box = pg.locator("textarea").last; box.fill(["我有一张 24G 显卡，两周时间，关注开放域问答。", "推荐值就好，继续。"][i]); box.press("Enter")
        pg.wait_for_function(f"() => document.querySelectorAll('.mo-msg-actions').length > {n}", timeout=180000); pg.wait_for_timeout(1500)
    pg.screenshot(path=f"{OUT}/proposal.png"); return pg.url

def task_create(pg):
    pg.goto(WEB + "/tasks/new"); pg.locator("textarea").first.fill("调研小模型检索增强问答（RAG）相对大模型闭卷问答的效果差距，给出三篇关键论文")
    o = pg.get_by_text("仅论文").first
    if o.count(): o.click()
    pg.get_by_role("button", name="创建并开始规划").click()
    pg.wait_for_url(lambda u: "/tasks/" in u and "/new" not in u, timeout=30000); ctx["task"] = pg.url
    pg.wait_for_function("() => /确认|计划|步骤|子问题/.test(document.body.innerText) && !/正在规划/.test(document.body.innerText)", timeout=300000)
    pg.wait_for_timeout(1500); pg.screenshot(path=f"{OUT}/task_plan.png")
    pg.get_by_role("button", name="批准执行").click()
    pg.get_by_role("button", name="确认批准").click()
    pg.wait_for_timeout(2500); pg.goto(ctx["task"].rsplit("/", 1)[0] + "/workflow"); pg.wait_for_timeout(2000)
    pg.get_by_role("button", name="开始执行").first.click(timeout=30000)
    c = pg.get_by_role("button", name="确认", exact=False)
    if c.count() and c.first.is_visible(): c.first.click()
    pg.wait_for_function("() => /已完成|报告已生成|生成报告|失败/.test(document.body.innerText)", timeout=900000)
    pg.wait_for_timeout(2000); pg.screenshot(path=f"{OUT}/task_run.png")
    body = pg.locator("body").inner_text(); assert "失败" not in body[:400], "task failed"
    return pg.url

def demo_pages(pg):
    r = api("POST", "/api/demo/seed", {}); tid = r.get("task_id") or r.get("id") or (r.get("task") or {}).get("id")
    assert tid, f"seed resp {str(r)[:200]}"
    subs = ["", "/plan", "/workflow", "/artifacts", "/evidence", "/comparison", "/basis", "/report", "/report/full", "/report/data", "/report/evidence"]
    for s in subs:
        pg.goto(f"{WEB}/tasks/{tid}{s}"); pg.wait_for_load_state("load"); pg.wait_for_timeout(800); pg.wait_for_timeout(400)
        body = pg.locator("body").inner_text()
        assert "页面出错" not in body and "加载失败" not in body, f"{s}: error text"
    pg.screenshot(path=f"{OUT}/demo_report.png"); return f"{len(subs)} pages tid={tid}"

def task_list(pg):
    pg.goto(WEB + "/tasks"); pg.wait_for_load_state("load"); pg.wait_for_timeout(800); return f"rows≈{pg.locator('a[href^=\"/tasks/\"]').count()}"


BIG = "\n\n".join(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "../../apps/api/mo_api/kernel", f)).read()
                   for f in ("subagents/manager.py", "hooks.py") if os.path.exists(os.path.join(os.path.dirname(os.path.abspath(__file__)), "../../apps/api/mo_api/kernel", f)))

def _ask(pg, q):
    n = pg.locator(".mo-msg-actions").count()
    box = pg.get_by_placeholder("发送给 Agent").first
    if not box.count(): box = pg.get_by_label("发送给 Agent").first
    box.fill(q); pg.get_by_role("button", name="发送消息").click()
    pg.wait_for_function(f"() => document.querySelectorAll('.mo-msg-actions').length > {n}", timeout=180000); pg.wait_for_timeout(1200)

def cache_nb(pg):
    pg.goto(WEB + "/agent/new"); pg.wait_for_url(lambda u: "/agent/" in u and not u.endswith("/new"), timeout=20000)
    ctx["nb2"] = pg.url; pg.wait_for_timeout(1500)
    pg.get_by_role("button", name="添加来源").first.click(); pg.get_by_role("button", name="粘贴文本").first.click()
    pg.get_by_label("标题（可选）").fill("kernel subagents"); pg.get_by_role("textbox", name="粘贴文本").fill(BIG[:60000])
    pg.get_by_role("button", name="添加文本").click(); pg.get_by_text("kernel subagents").first.wait_for(timeout=60000); pg.wait_for_timeout(3000)
    for q in ["SubagentManager 怎么限制并发？", "subagent/tool 事件在哪里发出，带哪些字段？", "HookBus 的 veto 事件是怎么工作的？", "总结一下子智能体结束时会发哪些事件。"]:
        _ask(pg, q)
    return f"len={len(BIG[:60000])}"

def cache_studio(pg):
    pg.goto(ctx["nb2"])
    for tile in ("术语卡片", "常见问题"):
        n = pg.get_by_text("个来源", exact=False).count()
        pg.get_by_role("button", name=tile).first.click()
        pg.get_by_text(f"{tile} · ", exact=False).first.wait_for(timeout=240000); pg.wait_for_timeout(1500)

def cache_guided(pg):
    pg.goto(ctx["nb2"]); pg.get_by_role("tab", name="引导学习").or_(pg.get_by_role("radio", name="引导学习")).or_(pg.get_by_role("button", name="引导学习")).first.click()
    pg.locator(".mo-guided-cta").click()
    pg.get_by_role("button", name="开始第 1 步").click(timeout=240000)
    for step in range(2):
        box = pg.get_by_label("你的回答"); box.wait_for(timeout=240000)
        box.fill("它通过一个信号量/计数限制同时运行的子智能体数量，超过的排队等待。")
        pg.get_by_role("button", name="提交").click()
        nxt = pg.get_by_role("button", name="下一步", exact=False).or_(pg.get_by_role("button", name="继续", exact=False))
        try:
            nxt.first.wait_for(timeout=240000); nxt.first.click()
        except Exception:
            pg.get_by_role("button", name="直接告诉我").click(); nxt.first.wait_for(timeout=240000); nxt.first.click()
        pg.wait_for_timeout(2000)
    return "2 steps"

FEATURES = [("nav", nav), ("settings", settings), ("nb_create", nb_create), ("nb_source", nb_source), ("nb_chat", nb_chat), ("nb_chat2", nb_chat2),
            ("nb_studio", nb_studio), ("nb_guided", nb_guided), ("proposal", proposal), ("task_create", task_create),
            ("demo_pages", demo_pages), ("task_list", task_list), ("cache_nb", cache_nb), ("cache_studio", cache_studio), ("cache_guided", cache_guided)]
with sync_playwright() as p:
    b = p.chromium.launch(); pg = b.new_page(viewport={"width": 1440, "height": 900})
    ctx["console"], ctx["bad"] = [], []
    pg.on("console", lambda m: m.type == "error" and ctx["console"].append(m.text[:200]))
    pg.on("pageerror", lambda e: ctx["console"].append("pageerror " + str(e)[:200]))
    pg.on("response", lambda r: r.status >= 400 and ctx["bad"].append(f"{r.status} {r.url[:120]}"))
    for n, f in FEATURES: run(pg, n, f)
    b.close()
json.dump(results, open(f"{OUT}/results-{LABEL}.json", "w"), ensure_ascii=False, indent=1)
print(f"{LABEL}: {sum(r['ok'] for r in results)}/{len(results)} pass")

"""Thinking level + folded process block, real frontend + real flash. Usage: e2e_thinking.py <web> <outdir>"""
import re, sys, time
from playwright.sync_api import sync_playwright
WEB, OUT = sys.argv[1:3]
SRC = "# tinyq 队列库\n\ntinyq 是一个最小任务队列。失败时按指数退避重试，最多 3 次（MAX_RETRY = 3），超过后写入死信队列 dead_letters。Scheduler.tick() 每秒检查延迟任务。"
def shot(pg, name):
    for w in (1440, 1280):
        pg.set_viewport_size({"width": w, "height": 900}); pg.wait_for_timeout(500)
        pg.screenshot(path=f"{OUT}/{name}-{w}.png")
with sync_playwright() as p:
    b = p.chromium.launch(headless=True); pg = b.new_page(viewport={"width": 1440, "height": 900})
    pg.goto(WEB + "/agent/new"); pg.wait_for_url(lambda u: "/agent/" in u and not u.endswith("/new"), timeout=30000)
    nb = pg.url; pg.get_by_text("添加来源").first.wait_for(timeout=20000)
    pg.get_by_role("button", name="添加来源").first.click(); pg.get_by_role("button", name="粘贴文本").first.click()
    pg.get_by_label("标题（可选）").fill("tinyq README"); pg.get_by_role("textbox", name="粘贴文本").fill(SRC)
    pg.get_by_role("button", name="添加文本").click(); pg.get_by_text("tinyq README").first.wait_for(timeout=30000); pg.wait_for_timeout(1500)
    trig = pg.get_by_role("button", name="思考程度：自动"); trig.wait_for(timeout=15000); trig.click()
    pg.get_by_role("menu", name="选择思考程度").wait_for(); shot(pg, "thinking-selector")
    pg.get_by_role("menuitemradio", name=re.compile("^高")).click()
    pg.get_by_role("button", name="思考程度：高").wait_for(timeout=15000)
    box = pg.get_by_label("发送给 Agent").first
    box.fill("tinyq 失败重试最多几次？超过后去哪里？请简要推理后回答。"); pg.get_by_role("button", name="发送消息").click()
    t0 = time.time(); live_seen = False
    while time.time() - t0 < 180:
        if pg.locator(".mo-process.is-live").count(): 
            if not live_seen: pg.screenshot(path=f"{OUT}/thinking-live-1440.png"); live_seen = True
        if pg.locator(".mo-msg-actions").count(): break
        pg.wait_for_timeout(400)
    pg.wait_for_timeout(2000)
    print("live block seen:", live_seen, "answer:", pg.locator(".mo-msg-actions").count() > 0)
    summ = pg.locator(".mo-process-summary").first
    print("summary:", summ.inner_text() if summ.count() else None, summ.get_attribute("aria-expanded") if summ.count() else None)
    shot(pg, "thinking-collapsed")
    summ.click(); pg.wait_for_timeout(500); shot(pg, "thinking-expanded")
    print("reasoning chars:", sum(len(t) for t in pg.locator(".mo-process-reasoning").all_inner_texts()))
    pg.reload(); pg.wait_for_timeout(3000)
    s2 = pg.locator(".mo-process-summary").first
    print("after reload:", s2.inner_text() if s2.count() else None, s2.get_attribute("aria-expanded") if s2.count() else None,
          "picker:", pg.get_by_role("button", name="思考程度：高").count())
    b.close()

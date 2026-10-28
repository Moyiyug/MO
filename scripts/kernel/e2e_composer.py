"""Composer visual check (no model calls). Usage: e2e_composer.py <web> <outdir> <prefix> [full]"""
import re, sys
from playwright.sync_api import sync_playwright
WEB, OUT, PRE = sys.argv[1:4]; FULL = len(sys.argv) > 4
def clip(pg):
    box = pg.locator("form.mo-composer--card").first.bounding_box()
    return {"x": max(0, box["x"] - 24), "y": max(0, box["y"] - 260), "width": box["width"] + 48, "height": box["height"] + 290}
with sync_playwright() as p:
    b = p.chromium.launch(headless=True); pg = b.new_page(viewport={"width": 1440, "height": 900})
    pg.goto(WEB + "/agent/new"); pg.wait_for_url(lambda u: "/agent/" in u and not u.endswith("/new"), timeout=30000)
    pg.get_by_text("添加来源").first.wait_for(timeout=20000)
    pg.get_by_role("button", name="添加来源").first.click(); pg.get_by_role("button", name="粘贴文本").first.click()
    pg.get_by_label("标题（可选）").fill("tinyq README"); pg.get_by_role("textbox", name="粘贴文本").fill("# tinyq\n最多重试 3 次，之后写入 dead_letters。")
    pg.get_by_role("button", name="添加文本").click(); pg.get_by_text("tinyq README").first.wait_for(timeout=30000); pg.wait_for_timeout(1500)
    box = pg.get_by_label("发送给 Agent").first
    for w in (1440, 1280):
        pg.set_viewport_size({"width": w, "height": 900}); pg.wait_for_timeout(500)
        box.fill(""); pg.mouse.click(5, 5); pg.wait_for_timeout(200)
        pg.screenshot(path=f"{OUT}/composer-{PRE}idle-{w}.png", full_page=False)
        if not FULL: continue
        box.fill("tinyq 失败重试最多几次？超过之后任务会进入哪里？请结合来源说明，并解释退避策略。"); box.focus(); pg.wait_for_timeout(300)
        pg.screenshot(path=f"{OUT}/composer-text-{w}.png")
        pg.get_by_role("button", name=re.compile("^思考程度")).click(); pg.get_by_role("menu", name="选择思考程度").wait_for()
        pg.wait_for_timeout(300); pg.screenshot(path=f"{OUT}/composer-menu-{w}.png"); pg.keyboard.press("Escape")
        tb = pg.locator(".mo-composer-bar").first.bounding_box()
        print(w, "bar height", round(tb["height"]), "composer", pg.locator("form.mo-composer--card .mo-composer-box").first.bounding_box())
    b.close()

"""Real run → Codex-style subagent rows: live (running) shot, then done + expanded + detail at 1440/1280."""
import sys, time
from playwright.sync_api import sync_playwright

WEB = sys.argv[1]; OUT = "/workspace/mo-ak/docs/screenshots/kernel"
PROMPT = ("请用 agent.task 在同一步里并行派三个子智能体：A 调研 permissions/approvals.py 的审批结果有哪几种；"
          "B 调研 subagents/manager.py 如何限制并发数和嵌套深度；C 调研 context/compaction.py 的压缩阈值。"
          "不要写文件。全部返回后用中文简要合并回答，引用文件路径。")
with sync_playwright() as p:
    b = p.chromium.launch(); pg = b.new_page(viewport={"width": 1440, "height": 900})
    pg.goto(f"{WEB}/settings/sandbox"); pg.wait_for_selector("[data-testid=kernel-runs]", timeout=30000)
    pg.get_by_label("研究问题").fill(PROMPT); pg.get_by_role("button", name="开始运行").click()
    t0 = time.time()
    pg.wait_for_selector("[data-testid=subagent-row]", timeout=180000)
    pg.wait_for_timeout(2500)
    pg.locator("[data-testid=subagent-row] .mo-subagent-toggle").first.click()
    pg.locator("[data-testid=subagent-timeline]").first.scroll_into_view_if_needed()
    pg.screenshot(path=f"{OUT}/subagents-live-1440.png")
    pg.wait_for_function("() => ![...document.querySelectorAll('[data-testid=kernel-run] .m3-badge')].some(b => b.innerText.includes('运行中'))",
                         timeout=600000)
    pg.wait_for_timeout(2000)
    print("done after", round(time.time() - t0, 1), "s")
    toggles = pg.locator("[data-testid=subagent-row] .mo-subagent-toggle")
    for i in range(toggles.count()):
        if pg.locator("[data-testid=subagent-row]").nth(i).get_attribute("data-state") != "open":
            toggles.nth(i).click()
    for w in (1440, 1280):
        pg.set_viewport_size({"width": w, "height": 900}); pg.wait_for_timeout(500)
        pg.locator("[data-testid=subagent-timeline]").first.scroll_into_view_if_needed()
        pg.screenshot(path=f"{OUT}/subagents-{w}.png", full_page=True)
    pg.locator(".mo-subagent-open").first.click(); pg.wait_for_selector("[data-testid=subagent-detail]")
    pg.wait_for_timeout(500); pg.screenshot(path=f"{OUT}/subagents-detail-1280.png")
    print(pg.locator("[data-testid=subagent-timeline]").first.inner_text()[:2500])
    b.close()

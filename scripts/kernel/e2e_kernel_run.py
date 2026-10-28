"""Real E2E: drive the web UI (no mocks) against a live API with MO_AGENT_KERNEL=on.

Starts a repository-research run from Settings → 沙箱, waits for the real approval popup raised
by the sandbox gate, screenshots it, approves once, then screenshots the subagent timeline."""
import sys, time
from playwright.sync_api import sync_playwright

WEB = sys.argv[1]; OUT = "/workspace/mo-ak/docs/screenshots/kernel"
PROMPT = ("请用 agent.task 在同一步里并行派两个子智能体：子任务A 调研 permissions/ 目录里审批（approval）流程如何工作；"
          "子任务B 调研 subagents/manager.py 如何限制并发数和嵌套深度。两个都返回后，把合并结论用 write 工具写入工作区根目录 NOTES.md，"
          "最后用中文简要回答，引用文件路径。")
with sync_playwright() as p:
    b = p.chromium.launch(); pg = b.new_page(viewport={"width": 1440, "height": 900})
    pg.goto(f"{WEB}/settings/sandbox"); pg.wait_for_selector("[data-testid=kernel-runs]", timeout=30000)
    pg.get_by_label("研究问题").fill(PROMPT); pg.get_by_role("button", name="开始运行").click()
    pg.wait_for_selector("[data-testid=kernel-run]", timeout=20000)
    t0 = time.time()
    pg.wait_for_selector("[data-testid=subagent-row]", timeout=180000)
    pg.wait_for_timeout(1500); pg.screenshot(path=f"{OUT}/e2e-timeline-running-1440.png", full_page=True)
    pg.wait_for_selector("[data-testid=kernel-approval-card]", timeout=400000)
    pg.wait_for_timeout(800); pg.screenshot(path=f"{OUT}/e2e-approval-real-1440.png")
    print("approval after", round(time.time() - t0, 1), "s:", pg.inner_text("[data-testid=kernel-approval-card]")[:400])
    pg.get_by_role("button", name="允许一次").click()
    pg.wait_for_function("() => !document.body.innerText.includes('运行中')", timeout=400000)
    pg.wait_for_timeout(1500); pg.screenshot(path=f"{OUT}/e2e-timeline-done-1440.png", full_page=True)
    print("done after", round(time.time() - t0, 1), "s")
    print(pg.inner_text("[data-testid=kernel-runs]")[:3000])
    b.close()

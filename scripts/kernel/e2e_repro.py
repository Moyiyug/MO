import os
"""Real-frontend repro e2e: drive /repro like a user (fill form, approve, answer question cards).

usage: e2e_repro.py <web> <api> <case-json> <outdir>
case: {"name","url","paper","notes","mode","prefer":[keywords for choice cards],"text":{topic: answer},"budget_s"}
Writes <outdir>/<name>.json with result row; screenshots <outdir>/<name>-{1440,1280}.png.
"""
import json, os, sys, time, urllib.request

from playwright.sync_api import sync_playwright

WEB, API, CASE, OUT = sys.argv[1], sys.argv[2], json.loads(sys.argv[3]), sys.argv[4]
os.makedirs(OUT, exist_ok=True)
NAME = CASE["name"]
PREFER = CASE.get("prefer") or ["CPU", "缩小", "小规模", "继续", "跳过", "诊断"]
TEXT = CASE.get("text") or {}
BUDGET = CASE.get("budget_s", int(os.environ.get("REPRO_E2E_BUDGET_S", "3600")))
log = []


def api(path):
    with urllib.request.urlopen(API + path, timeout=30) as r:
        return json.loads(r.read())


def say(*a):
    msg = " ".join(str(x) for x in a)
    log.append(msg)
    print(f"[{NAME}] {msg}", flush=True)


def answer_cards(pg, run):
    for q in run["pending_questions"]:
        box = pg.locator(f"[data-qid='{q['id']}']")
        kind = q["kind"]
        if kind in ("choice", "scale"):
            labels = [o["label"] for o in q["options"]]
            pick = next((l for k in PREFER for l in labels if k.lower() in l.lower()), labels[0] if labels else None)
            if pick:
                box.get_by_text(pick, exact=True).first.click()
            say("answer", q["id"], kind, "->", pick)
        elif kind == "confirm":
            want = TEXT.get("confirm", "是")
            box.get_by_text(want, exact=True).first.click()
            say("answer", q["id"], "confirm ->", want)
        else:
            val = TEXT.get(q["topic"]) or TEXT.get(kind) or ("hf_dummy_token_for_e2e" if kind == "secret" else "没有，请按你的判断用最小可行方案继续")
            box.locator("input").first.fill(val)
            say("answer", q["id"], kind, "->", "***" if kind == "secret" else val)
    pg.get_by_test_id("repro-answer-submit").click()


def main():
    t0 = time.time()
    row = {"repo": NAME, "url": CASE["url"], "result": "error", "question_rounds": 0, "approvals": 0, "secs": 0, "cost_cny": 0}
    with sync_playwright() as p:
        b = p.chromium.launch()
        pg = b.new_page(viewport={"width": 1440, "height": 900})
        errors = []
        pg.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
        pg.goto(WEB + "/repro"); pg.wait_for_load_state("load")
        pg.get_by_label("仓库地址").fill(CASE["url"])
        if CASE.get("paper"): pg.get_by_label("论文（可选）").fill(CASE["paper"])
        if CASE.get("notes"): pg.get_by_label("补充说明（可选）").fill(CASE["notes"])
        if CASE.get("mode") == "diagnose": pg.get_by_role("radio", name="只诊断不运行").click()
        pg.get_by_test_id("repro-start").click()
        pg.wait_for_url(lambda u: "/repro/" in u, timeout=180000)
        rid = pg.url.rstrip("/").rsplit("/", 1)[-1]
        row["run_id"] = rid
        say("run", rid)
        shot_q = shot_a = False
        while True:
            run = api(f"/repro/runs/{rid}")
            if time.time() - t0 > BUDGET:
                say("budget exhausted; cancelling")
                urllib.request.urlopen(urllib.request.Request(f"{API}/repro/runs/{rid}/cancel", method="POST", data=b"{}", headers={"Content-Type": "application/json"}))
                row["result"] = "timeout"
                break
            appr = [a for a in api("/kernel/approvals")["items"] if a["session_id"] == run.get("session_id")]
            if appr:
                card = pg.get_by_test_id("repro-approval").first
                card.wait_for(timeout=15000)
                if not shot_a:
                    pg.screenshot(path=f"{OUT}/{NAME}-approval.png"); shot_a = True
                say("approve:", appr[0]["reason"][:120])
                card.get_by_role("button", name="允许一次").click()
                row["approvals"] += 1
                pg.wait_for_timeout(1500)
                continue
            if run["status"] == "needs_user" and run["pending_questions"]:
                pg.get_by_test_id("repro-question-form").wait_for(timeout=15000)
                if not shot_q:
                    pg.screenshot(path=f"{OUT}/{NAME}-question.png"); shot_q = True
                answer_cards(pg, run)
                pg.wait_for_timeout(2500)
                continue
            if run["status"] in ("done", "failed", "cancelled", "blocked") or (run["status"] == "needs_user" and not run["pending_questions"]):
                row["result"] = run.get("verdict") or run["status"]
                break
            pg.wait_for_timeout(3000)
        run = api(f"/repro/runs/{rid}")
        for _ in range(20):  # the dev server can blip; keep watching the run instead of dying
            try:
                pg.reload(); pg.wait_for_load_state("load"); break
            except Exception as e:  # noqa: BLE001
                say("reload failed, retrying:", str(e).splitlines()[0]); time.sleep(15)
        pg.wait_for_timeout(2500)
        pg.screenshot(path=f"{OUT}/{NAME}-1440.png")
        pg.set_viewport_size({"width": 1280, "height": 800}); pg.wait_for_timeout(800)
        pg.screenshot(path=f"{OUT}/{NAME}-1280.png")
        b.close()
    row.update(status=run["status"], verdict=run.get("verdict"), stage=run["stage"], question_rounds=run["question_rounds"],
               rounds=run["rounds"], secs=round(time.time() - t0), active_s=run.get("active_s"), cost_cny=run.get("cost_cny"),
               requests=run["usage"]["requests"], cache_hit_rate=run["usage"]["cache_hit_rate"], summary=(run.get("summary") or "")[:400],
               error=run.get("error"), steps=len(run.get("steps") or []), console_errors=errors[:5], log=log)
    json.dump(row, open(f"{OUT}/{NAME}.json", "w"), ensure_ascii=False, indent=1)
    say("RESULT", row["result"], row["secs"], "s ¥", row["cost_cny"])


main()

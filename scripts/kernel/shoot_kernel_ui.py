import json
from playwright.sync_api import sync_playwright
OUT="/workspace/mo-ak/docs/screenshots/kernel"
FIX={"items":[{"id":"demo1","session_id":"s","tool":"bash","call_id":"c1","kind":"network",
 "reason":"network access to non-whitelisted hosts: example.com",
 "detail":{"network":["example.com"],"command":"curl -sSL https://example.com/data.csv -o data.csv"},"asked_at":0}]}
with sync_playwright() as p:
    b=p.chromium.launch()
    for w in (1440,1280):
        pg=b.new_page(viewport={"width":w,"height":900})
        pg.goto("http://localhost:5199/settings/sandbox"); pg.wait_for_selector("[data-testid=sandbox-status]",timeout=20000)
        pg.wait_for_timeout(500); pg.screenshot(path=f"{OUT}/sandbox-{w}.png")
        pg.route("**/kernel/approvals", lambda r: r.fulfill(status=200, content_type="application/json", body=json.dumps(FIX)) if r.request.method=="GET" else r.abort())
        pg.reload(); pg.wait_for_selector("[data-testid=kernel-approval-card]",timeout=20000)
        pg.wait_for_timeout(600); pg.screenshot(path=f"{OUT}/approval-{w}.png")
        pg.close()
    b.close()
print("ok")

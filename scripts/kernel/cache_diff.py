"""For each request: best earlier request by common prefix; print where it diverges (from MO_PROMPT_TRACE)."""
import json, sys, os, glob
d = sys.argv[1]; site_filter = sys.argv[2] if len(sys.argv) > 2 else ""
rows = [json.loads(l) for l in open(f"{d}/cache.jsonl") if l.strip()]
def load(r):
    return json.load(open(f"{d}/prompt-trace/{r['trace']}"))["request"]
seen = []
for r in rows:
    fp = r["fp"]; best, bi = None, -1
    for p in seen:
        if p["fp"]["tools"] != fp["tools"]: continue
        i = 0
        while i < min(len(p["fp"]["messages"]), len(fp["messages"])) and p["fp"]["messages"][i] == fp["messages"][i]: i += 1
        if i > bi: best, bi = p, i
    seen.append(r)
    if site_filter not in r["site"]: continue
    miss = r.get("prompt_cache_miss_tokens", 0); n = len(fp["messages"])
    line = f"#{r['seq']} {r['site']} msgs={n} miss={miss} hit={r.get('prompt_cache_hit_tokens',0)} common={bi}"
    if best and 0 <= bi < n and bi < len(best["fp"]["messages"]):
        a, b = load(best)["messages"][bi], load(r)["messages"][bi]
        sa, sb = json.dumps(a, ensure_ascii=False), json.dumps(b, ensure_ascii=False)
        j = 0
        while j < min(len(sa), len(sb)) and sa[j] == sb[j]: j += 1
        line += f"\n    prev#{best['seq']} {best['site']} diverge char {j}: ...{sa[max(0,j-60):j+80]!r}\n    now: ...{sb[max(0,j-60):j+80]!r}"
    elif not best: line += " (no earlier request with same tools)"
    print(line)

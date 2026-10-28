"""Per-feature / per-call-site prompt-cache report from MO_CACHE_LOG (+ optional e2e results for time windows).
Usage: cache_report.py cache.jsonl [results.json]"""
import json, sys, collections
rows = [json.loads(l) for l in open(sys.argv[1]) if l.strip()]
wins = json.load(open(sys.argv[2])) if len(sys.argv) > 2 else []
def feat(ts):
    for w in wins:
        if "t0" in w and w["t0"] <= ts <= w["t1"] + 2: return w["feature"]
    return "-"
agg = collections.defaultdict(lambda: [0, 0, 0]); breaks = collections.defaultdict(collections.Counter)
last = {}
for r in rows:
    hit, miss = r.get("prompt_cache_hit_tokens", 0), r.get("prompt_cache_miss_tokens", 0)
    key = (feat(r["ts"]), r["site"]); a = agg[key]; a[0] += hit; a[1] += miss; a[2] += 1
    fp = r["fp"]; prev = last.get(r["site"])
    if prev:
        if prev["header"] != fp["header"]: breaks[key]["header(tools/config) changed" if prev["tools"] == fp["tools"] else "tools changed"] += 1
        else:
            pm, cm = prev["messages"], fp["messages"]; i = 0
            while i < min(len(pm), len(cm)) and pm[i] == cm[i]: i += 1
            if i == 0: breaks[key]["msg[0] differs (system)"] += 1
            elif i < len(pm) and i < len(cm): breaks[key][f"diverge at msg[{i}] {cm[i].split(':')[0]}"] += 1
    else: breaks[key]["first call"] += 1
    last[r["site"]] = fp
tot = [0, 0]
print(f"{'feature':12} {'site':40} {'n':>3} {'hit%':>6} {'miss':>7}  breaks")
for (f, s), (h, m, n) in sorted(agg.items()):
    tot[0] += h; tot[1] += m
    print(f"{f:12} {s:40} {n:3} {100*h/max(1,h+m):6.1f} {m:7}  {dict(breaks[(f, s)])}")
print(f"TOTAL hit {100*tot[0]/max(1,sum(tot)):.1f}%  hit={tot[0]} miss={tot[1]}")

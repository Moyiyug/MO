"""``paper_numbers`` (expected values from README result tables / paper text / PaperQA) and
``compare_results`` (deterministic deltas; the model never does the arithmetic)."""

from __future__ import annotations

import json
import re
from pathlib import Path, PureWindowsPath

METRIC_WORDS = r"(acc(?:uracy)?|top-?1|top-?5|f1|bleu|rouge(?:-l)?|map|miou|iou|auc|loss|perplexity|ppl|psnr|ssim|" \
               r"precision|recall|rmse|mae|mse|r2|em|exact match|wer|cer|fid|准确率|召回率)"
_ROW = re.compile(r"^\s*\|(.+)\|\s*$")
_NUM = re.compile(r"^-?\d+(?:\.\d+)?%?$")
_INLINE = re.compile(r"(?<![\w.])" + METRIC_WORDS + r"(?![\w.])"
                     r"(?:\s*[:=：]\s*|\s+(?:(?:was|is|of|at|为|达到)\s*)?)"
                     r"(-?\d+(?:\.\d+)?)(?!\w|[.,]\d)\s*(%)?", re.I)


def command_summary(step: dict) -> str:
    command = step.get("command") or ""
    argv = step.get("argv")
    if argv is None and command.startswith("["):
        try:
            argv = json.loads(command)
        except ValueError:
            pass
    if isinstance(argv, list) and argv and all(isinstance(arg, str) for arg in argv):
        parts = [PureWindowsPath(argv[0]).name, *argv[1:]]
        command = " ".join(f'"{part}"' if " " in part else part for part in parts)
    return command.replace("\r", " ").replace("\n", " ")


def target_metric_rows(target: dict | None, steps: list[dict]) -> list[dict]:
    """Project fixed target values and observations recorded by its execution step."""
    target = target or {}
    step = next((step for step in reversed(steps) if step.get("target_checks")), {})
    checks = step.get("target_checks", {})
    linked = not any(checks.get(key) is False for key in (
        "target:sources", "target:approved_snapshot", "target:environment", "target:stdout_complete"))
    observations = {obs["metric"]: obs for obs in step.get("observations", []) if obs.get("log")} if linked else {}
    rows = []
    for metric in target.get("metrics", []):
        name = metric["name"]
        observation = observations.get(name)
        rows.append({"metric": name, "paper": metric["value"], "unit": metric.get("unit", "number"),
                     "evidence": observation, "ours": observation["value"] if observation else None,
                     "within_tol": checks.get(f"target:{name}") if observation else None})
    return rows


def _tables(text: str) -> list[list[list[str]]]:
    tables, cur = [], []
    for line in text.splitlines():
        m = _ROW.match(line)
        if m:
            cells = [c.strip().strip("*` ") for c in m.group(1).split("|")]
            if all(re.fullmatch(r":?-{2,}:?", c) for c in cells if c):
                continue
            cur.append(cells)
        elif cur:
            tables.append(cur)
            cur = []
    if cur:
        tables.append(cur)
    return tables


def numbers_from_text(text: str, source: str, hint: str = "") -> list[dict]:
    claims: list[dict] = []
    for t in _tables(text):
        if len(t) < 2:
            continue
        header = t[0]
        for row in t[1:]:
            for j, cell in enumerate(row):
                if j < len(header) and _NUM.match(cell.replace(",", "")) and j > 0:
                    metric = header[j]
                    if not re.search(METRIC_WORDS, metric, re.I) and not re.search(METRIC_WORDS, " ".join(header), re.I):
                        continue
                    claims.append({"table": " | ".join(header)[:120], "setting": row[0][:80], "metric": metric[:40],
                                   "value": float(cell.rstrip("%").replace(",", "")), "percent": cell.endswith("%") or "%" in metric,
                                   "source": source})
    for m in _INLINE.finditer(text):
        line_start = text.rfind("\n", 0, m.start()) + 1
        line_end = text.find("\n", m.end())
        quote = text[line_start: line_end if line_end > 0 else None].strip()[:200]
        claims.append({"metric": m.group(1), "value": float(m.group(2)), "percent": bool(m.group(3)),
                       "quote": quote, "source": source})
    if hint:
        words = [w.lower() for w in re.findall(r"\w+", hint) if len(w) > 2]
        scored = sorted(claims, key=lambda c: -sum(w in (str(c.get("setting", "")) + str(c.get("quote", "")) +
                                                          str(c.get("table", "")) + c["metric"]).lower() for w in words))
        claims = scored
    seen, out = set(), []
    for c in claims:
        key = (c["metric"].lower(), c["value"], c.get("setting"))
        if key not in seen:
            seen.add(key)
            out.append(c)
    return out[:40]


def readme_numbers(root: Path, hint: str = "") -> list[dict]:
    from .planner import readme_of

    name, text = readme_of(root)
    return numbers_from_text(text, f"README:{name}", hint) if name else []


def compare(rows: list[dict], scale_note: str | None = None) -> dict:
    out = []
    for r in rows:
        paper, ours = r.get("paper"), r.get("ours")
        tol = r.get("tolerance")
        row = {"metric": r.get("metric"), "paper": paper, "ours": ours, "setting": r.get("setting")}
        if scale_note:
            row.update(delta=None, rel_delta=None, within_tol=None, note="缩小规模运行，数值不可直接对比")
        elif paper is None or ours is None:
            row.update(delta=None, rel_delta=None, within_tol=None, note="缺少一侧数值，无法对比")
        else:
            delta = float(ours) - float(paper)
            rel = delta / abs(float(paper)) if paper else None
            if tol is None:
                tol = max(abs(float(paper)) * 0.05, 0.01)
            row.update(delta=round(delta, 6), rel_delta=round(rel, 4) if rel is not None else None,
                       tolerance=tol, within_tol=abs(delta) <= float(tol))
            hib = r.get("higher_is_better")
            if hib is not None and not row["within_tol"]:
                row["direction"] = "better" if (delta > 0) == bool(hib) else "worse"
        out.append(row)
    checked = [r for r in out if r["within_tol"] is not None]
    return {"rows": out, "within_tol": sum(1 for r in checked if r["within_tol"]), "compared": len(checked),
            "scale_note": scale_note,
            "comparable": scale_note is None,
            "summary": (f"{sum(1 for r in checked if r['within_tol'])}/{len(checked)} 项在容差内"
                        + ("；缩小规模运行，数值不可与论文直接对比" if scale_note else ""))}

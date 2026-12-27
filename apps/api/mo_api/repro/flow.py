"""Deterministic reproduction state machine (plan §1.1).

MO decides only *which stage we are in, which skill to load, when the run must stop for the
user, and whether a claimed result is backed by evidence*. The model does the work.
Completion is judged from recorded evidence (verified ``run_and_verify`` steps), never from
the model's words (PaperBench/SetupBench "false completion" failure mode)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

STAGES = ("intake", "plan", "probe", "setup", "smoke", "experiment", "compare", "report")
STAGE_ZH = {"intake": "接收", "plan": "读仓库定计划", "probe": "探测环境", "setup": "装环境",
            "smoke": "冒烟测试", "experiment": "跑实验", "compare": "对照结果", "report": "出报告"}
STATUSES = ("pending", "running", "needs_user", "blocked", "done", "failed", "cancelled", "stale")
VERDICTS = ("reproduced", "partially_reproduced", "not_reproduced", "blocked", "diagnosed")
VERDICT_ZH = {"reproduced": "已复现", "partially_reproduced": "部分复现", "not_reproduced": "未复现",
              "blocked": "受阻", "diagnosed": "已诊断"}

# stage -> skills appended (as a tool result) when the agent enters the stage
STAGE_SKILLS: dict[str, tuple[str, ...]] = {
    "plan": ("readme-to-plan",),
    "probe": (),
    "setup": ("python-ml-setup",),
    "smoke": (),
    "experiment": ("data-and-weights",),
    "compare": ("honest-reporting",),
    "report": (),
}
# hook for generality: other ecosystems register their own stage skills here later
ECOSYSTEM_SKILLS: dict[str, dict[str, tuple[str, ...]]] = {"python-ml": STAGE_SKILLS}


class FlowError(ValueError):
    pass


@dataclass
class Evidence:
    stage: str
    cmd: str
    exit_code: int | None
    verified: bool
    checks: dict[str, Any] = field(default_factory=dict)
    metrics: dict[str, float] = field(default_factory=dict)
    step_id: str | None = None
    logs: dict = field(default_factory=dict)
    observations: list[dict] = field(default_factory=list)
    target_checks: dict[str, bool] = field(default_factory=dict)


@dataclass
class Flow:
    mode: str = "reproduce"  # reproduce | diagnose
    os_name: str = "linux"
    has_gpu: bool | None = None
    stage: str = "intake"
    visited: list[str] = field(default_factory=lambda: ["intake"])
    evidence: list[Evidence] = field(default_factory=list)
    loaded_skills: list[str] = field(default_factory=list)
    verdict: str | None = None

    def skills_for(self, stage: str) -> list[str]:
        if self.mode == "diagnose":
            return [] if "diagnose-only" in self.loaded_skills else ["diagnose-only"]
        names = list(STAGE_SKILLS.get(stage, ()))
        if stage in ("setup", "smoke") and self.os_name == "windows":
            names.append("windows-quirks")
        if stage in ("smoke", "experiment") and self.has_gpu is False:
            names.append("scale-down")
        return [n for n in names if n not in self.loaded_skills]

    def enter(self, stage: str) -> list[str]:
        """Move to ``stage``; returns skills to load now. Going back (retry) is allowed,
        skipping forward past ``setup`` without evidence is not."""
        if stage not in STAGES:
            raise FlowError(f"unknown stage {stage!r}; stages: {', '.join(STAGES)}")
        if self.mode == "diagnose" and stage not in ("intake", "plan", "probe", "report"):
            raise FlowError("diagnose 模式只诊断不执行：只能用 plan/probe/report 阶段")
        target, current = STAGES.index(stage), STAGES.index(self.stage)
        if self.mode != "diagnose" and target >= STAGES.index("experiment") and not self.verified_in(("smoke", "setup", "experiment")):
            raise FlowError("进入跑实验/对照/报告前，至少要有一次 run_and_verify 验证通过的冒烟测试；"
                            "若确实跑不通，请直接用 repro_report 给出 not_reproduced/blocked 结论")
        if target > current + 2 and self.mode != "diagnose":
            raise FlowError(f"不能从「{STAGE_ZH[self.stage]}」直接跳到「{STAGE_ZH[stage]}」，请按阶段推进")
        self.stage = stage
        if stage not in self.visited:
            self.visited.append(stage)
        skills = self.skills_for(stage)
        self.loaded_skills += skills
        return skills

    def record(self, ev: Evidence) -> None:
        self.evidence.append(ev)

    def verified_in(self, stages: tuple[str, ...]) -> bool:
        return any(e.verified and e.stage in stages for e in self.evidence)

    def judge(self, claimed: str, *, scaled: bool = False, off_tolerance: bool = False,
              target_verified: bool = False, target_reason: str | None = None,
              evidence: list[Evidence] | None = None) -> tuple[str, str | None]:
        """Return (verdict, downgrade_reason). Evidence caps what the model may claim."""
        if claimed not in VERDICTS:
            raise FlowError(f"verdict must be one of {', '.join(VERDICTS)}")
        if self.mode == "diagnose":
            return ("diagnosed", None if claimed == "diagnosed" else "diagnose 模式的结论只能是 diagnosed")
        recorded = self.evidence if evidence is None else evidence
        def meaningful(stages):
            return any(e.verified and e.stage in stages and
                       (e.metrics or e.checks.get("regex") or e.target_checks.get("target:assertion")
                        or e.target_checks.get("target:test_framework"))
                       for e in recorded)
        exp = target_verified or meaningful(("experiment",))
        smoke = meaningful(("smoke", "setup"))
        if claimed == "reproduced" and not exp:
            if smoke:
                return "partially_reproduced", "没有通过验证的实验步骤（只有冒烟测试），降级为部分复现"
            return "not_reproduced", "没有任何通过验证的运行证据，不能判定为已复现"
        if claimed == "reproduced" and scaled:
            return "partially_reproduced", "缩小了规模/配置运行，原始设定下的数值没有被复现，只能算部分复现"
        if claimed == "reproduced" and off_tolerance:
            return "partially_reproduced", "有指标超出容差，只能算部分复现"
        if claimed == "reproduced" and not target_verified:
            return "partially_reproduced", target_reason or "尚未固定并验证验收目标，不能判定完整复现"
        if claimed == "partially_reproduced" and not (exp or smoke):
            return "not_reproduced", "没有任何通过验证的运行证据，不能判定为部分复现"
        return claimed, None

    def to_dict(self) -> dict[str, Any]:
        return {"mode": self.mode, "stage": self.stage, "visited": self.visited,
                "loaded_skills": self.loaded_skills, "verdict": self.verdict,
                "evidence": [e.__dict__ for e in self.evidence]}

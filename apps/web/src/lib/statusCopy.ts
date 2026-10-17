export type NextStepKind = 'open_artifact' | 'open_evidence' | 'recheck' | 'view_section' | 'none'

export interface IssueCopy {
  /** 一句话，尽量不超过 24 字。 */
  title: string
  /** 对读者意味着什么。 */
  impact: string
  /** 下一步建议。 */
  next: string
  nextKind: NextStepKind
}

export const QUALITY_ISSUE_COPY: Record<string, IssueCopy> = {
  ACTIONABILITY_INCOMPLETE: {
    title: '建议不够具体',
    impact: '读者看完仍不知道下一步该做什么。',
    next: '在建议里写清适用场景和取舍。',
    nextKind: 'view_section',
  },
  CLAIM_EVIDENCE_REQUIRED: {
    title: '有论断没有证据支撑',
    impact: '这些论断暂时没有依据',
    next: '补充证据或把它降级为"待确认"',
    nextKind: 'open_evidence',
  },
  CLAIM_REFERENCE_MISSING: {
    title: '引用了一条不存在的论断',
    impact: '正文指向的论断对不上。',
    next: '核对论断编号，删掉失效引用。',
    nextKind: 'view_section',
  },
  COMPARISON_AXIS_DUPLICATE: {
    title: '对比维度有重复',
    impact: '同一维度被算了两次，排名会偏。',
    next: '合并重复维度后再看排名。',
    nextKind: 'view_section',
  },
  COMPARISON_CLAIM_UNRESOLVED: {
    title: '对比里有对不上的论断',
    impact: '有的比较没有落到现有论断上。',
    next: '把比较改回已有论断，或补上论断。',
    nextKind: 'view_section',
  },
  COMPARISON_COVERAGE_MISSING: {
    title: '对比没有覆盖全部方案',
    impact: '缺席的方案没有被放在同一标准下。',
    next: '补上缺失方案，或说明为什么不比。',
    nextKind: 'view_section',
  },
  COMPARISON_EVIDENCE_MISMATCH: {
    title: '对比用的证据对不上',
    impact: '格子里的判断和所引证据不一致。',
    next: '换成能支撑该格的证据。',
    nextKind: 'open_evidence',
  },
  COMPARISON_EVIDENCE_REPO_MISMATCH: {
    title: '证据不属于被比的仓库',
    impact: '这条证据说的是另一个仓库。',
    next: '换成该仓库自己的证据。',
    nextKind: 'open_evidence',
  },
  CONCLUSION_STATUS_MISMATCH: {
    title: '结论强弱和证据不符',
    impact: '结论写得比证据能支撑的更满。',
    next: '按证据把结论改成更谨慎的说法。',
    nextKind: 'view_section',
  },
  CROSS_SOURCE_SYNTHESIS_LIMITED: {
    title: '来源种类偏少',
    impact: '结论主要来自单一类材料。',
    next: '再补一类独立来源后复检。',
    nextKind: 'open_evidence',
  },
  DECISION_FIELD_REQUIRED: {
    title: '决策备忘缺少必要内容',
    impact: '建议缺少场景、理由或备选。',
    next: '到科研产物里补全决策备忘。',
    nextKind: 'open_artifact',
  },
  EDITOR_UNAPPROVED_CLAIM: {
    title: '编辑改动了已确认的论断',
    impact: '正文和当初确认的论断不再一致。',
    next: '恢复已确认的说法，或重新确认。',
    nextKind: 'view_section',
  },
  EVIDENCE_REFERENCE_MISSING: {
    title: '有论断找不到对应证据',
    impact: '这些论断暂时没有依据',
    next: '查看相关论断，补证据或删掉该论断',
    nextKind: 'open_evidence',
  },
  EVIDENCE_TASK_MISMATCH: {
    title: '用了其他任务的证据',
    impact: '这条证据不属于当前研究。',
    next: '换成本任务自己的证据。',
    nextKind: 'open_evidence',
  },
  EXPERIMENT_FIELD_REQUIRED: {
    title: '实验计划缺少必要内容',
    impact: '实验步骤或判断标准不完整。',
    next: '到科研产物里补全实验计划。',
    nextKind: 'open_artifact',
  },
  FALSIFICATION_CRITERIA_REQUIRED: {
    title: '缺少怎样算被推翻',
    impact: '假设写了，但没有说明如何证伪。',
    next: '为每条假设补上证伪标准。',
    nextKind: 'open_artifact',
  },
  GROUNDING_CRITICAL_UNRESOLVED: {
    title: '关键事实仍未落地',
    impact: '重要说法编辑后还是没有依据。',
    next: '补上能核对的证据，或改弱说法。',
    nextKind: 'open_evidence',
  },
  INTERNAL_ID_LEAKED: {
    title: '正文露出了内部编号',
    impact: '读者会看到不该出现的内部标记。',
    next: '把内部编号改成读者能懂的说法。',
    nextKind: 'view_section',
  },
  MODEL_ENHANCEMENT_FAILED: {
    title: '叙述增强没有完成',
    impact: '这一版用了更生硬的标准表述。',
    next: '可以复检，或接受当前表述后继续读。',
    nextKind: 'recheck',
  },
  MODEL_INFERENCE_LABELED_FACT: {
    title: '推断被写成了事实',
    impact: '模型的推断被标成了已核实事实。',
    next: '把标签改成推断，或补上直接证据。',
    nextKind: 'view_section',
  },
  NARRATIVE_CLAIM_ANCHOR_INVALID: {
    title: '叙述和论断对不上',
    impact: '正文句子没有锚到当前论断或证据。',
    next: '改写该句，或重新生成这一章。',
    nextKind: 'view_section',
  },
  NARRATIVE_GENERATION_INCOMPLETE: {
    title: '叙述没有写完',
    impact: '报告正文不完整，不能确认。',
    next: '重新生成未完成的章节后再复检。',
    nextKind: 'recheck',
  },
  NARRATIVE_SECTION_MISSING: {
    title: '有章节没有生成',
    impact: '报告不完整，不能确认',
    next: '按最新规则复检，或重新生成该章节',
    nextKind: 'recheck',
  },
  NUMERIC_SOURCE_CONTEXT_MISSING: {
    title: '数字没有说来源',
    impact: '读者不知道这个数从哪来、能否比较。',
    next: '在数字旁写上来源和测量条件。',
    nextKind: 'view_section',
  },
  PROPOSED_EXPERIMENT_PRESENTED_AS_COMPLETED: {
    title: '打算做的实验写成了已完成',
    impact: '读者会以为这些结果已经测过。',
    next: '改成“计划验证”，不要写成已完成。',
    nextKind: 'view_section',
  },
  QUESTION_COVERAGE_INCOMPLETE: {
    title: '研究问题没有答完',
    impact: '最初的问题里还有没回应的部分。',
    next: '在对应章节补答，或标明尚未回答。',
    nextKind: 'view_section',
  },
  READING_LENGTH_HINT: {
    title: '篇幅提示',
    impact: '这只是阅读长度提示，不阻止确认。',
    next: '可以继续读，不必为此单独处理。',
    nextKind: 'none',
  },
  REPORT_LANGUAGE_MISMATCH: {
    title: '报告语言和请求不一致',
    impact: '正文语言不是这次要求的语言。',
    next: '按目标语言重新生成后再复检。',
    nextKind: 'recheck',
  },
  REPRODUCTION_NOT_RUN: {
    title: '本次没有实际复现',
    impact: '相关结论按"未复现"处理，只作参考',
    next: '如需验证，可在计划里开启冒烟测试后重跑',
    nextKind: 'none',
  },
  REPRODUCTION_RUN_LOG_REQUIRED: {
    title: '缺少复现运行记录',
    impact: '报告里写了"已复现"，但没有对应的运行日志可查',
    next: '去科研产物里补充运行日志，或把相关说法改为未复现',
    nextKind: 'open_artifact',
  },
  REQUIRED_ARTIFACT_MISSING: {
    title: '缺少必要的研究产物',
    impact: '报告依赖的产物还没有生成。',
    next: '先完成对应的研究产物再看报告。',
    nextKind: 'open_artifact',
  },
  RESEARCH_OBJECT_MISMATCH: {
    title: '研究对象和任务不一致',
    impact: '报告讨论的对象不是这次要研究的。',
    next: '核对仓库和问题，重新生成报告。',
    nextKind: 'view_section',
  },
  SNAPSHOT_ARTIFACT_REFERENCE_INVALID: {
    title: '报告引用的产物无效',
    impact: '快照指向的产物版本对不上。',
    next: '重新生成报告，让它指向当前产物。',
    nextKind: 'open_artifact',
  },
  SOURCE_QUALITY_LIMITED: {
    title: '来源质量有限',
    impact: '主要依据来自低可信度来源',
    next: '补充官方文档、论文或代码证据',
    nextKind: 'open_evidence',
  },
  STATIC_ASSESSMENT_OVERCLAIM: {
    title: '静态判断写得过满',
    impact: '只看了代码，结论却像已经跑过。',
    next: '写明这是静态判断，不要写成实测。',
    nextKind: 'view_section',
  },
  STATIC_COMPARISON_RUN_LOG: {
    title: '静态对比缺少运行记录',
    impact: '比较里出现了运行结论，但没有日志。',
    next: '补运行日志，或改回静态比较。',
    nextKind: 'open_artifact',
  },
  STATIC_EVIDENCE_PRESENTED_AS_RUNTIME: {
    title: '把静态分析当成了运行结果',
    impact: '读者会误以为这是实测',
    next: '把相关数字标注为"静态分析"',
    nextKind: 'view_section',
  },
  UNCERTAINTY_HANDLING_LIMITED: {
    title: '对不确定性交代不够',
    impact: '读者可能高估结论的把握',
    next: '在对应章节补充适用条件和局限',
    nextKind: 'view_section',
  },
}

export const FALLBACK_ISSUE_COPY: IssueCopy = {
  title: '有一项质量检查未通过',
  impact: '这一项会影响报告能否被确认。',
  next: '展开“技术详情”查看原因。',
  nextKind: 'none',
}

export function issueCopyFor(code: string): IssueCopy {
  return QUALITY_ISSUE_COPY[code] ?? FALLBACK_ISSUE_COPY
}

export function isRawCode(text: string): boolean {
  return /^[A-Z][A-Z0-9_]{5,}$/.test(text)
}

export function readableIssueMessage(code: string, message: string): string {
  if (!message || isRawCode(message)) return issueCopyFor(code).impact
  return message
}

export function regenerationNextStep(code: string): string {
  if (code === 'RESEARCH_REPLAN_REQUIRED') return '回到研究计划，批准新计划后再单独执行。'
  if (code === 'FULL_REGENERATION_REQUIRED') return '使用同一研究契约下的全量报告重建，不要改走研究计划重规划。'
  return '查看报告恢复说明。'
}

const KNOWN = new Set(['', 'reader-support-v1', 'reader-support-v2'])

export function readerContractSupported(version: string | null | undefined): boolean {
  return version == null || KNOWN.has(version)
}

export function recoveryContextFromProgress<T extends { recovery?: unknown }>(progress: T): T['recovery'] {
  return progress.recovery
}

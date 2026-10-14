/** Plain-language text for repo-ingest failure codes; unknown codes return null. */
const INGEST_FAILURE_TEXT: Record<string, string> = {
  INGEST_CONTENT_LIMIT: '仓库过大：去掉文档、测试和第三方代码后，核心代码仍超过导入上限，无法分析。可以换一个更小的仓库，或在设置里调高仓库导入上限。',
  INGEST_TIMEOUT: '仓库下载超时，可能是网络较慢或仓库太大，请稍后重试。',
  INGEST_NOT_FOUND: '找不到这个仓库，请检查地址是否正确、仓库是否公开。',
  INGEST_FORBIDDEN: '没有权限读取这个仓库（可能是私有仓库或访问令牌无效）。',
  INGEST_INVALID: '仓库地址无效，请检查链接。',
  INGEST_TRANSIENT: '下载仓库时网络出错，请稍后重试。',
  INGEST_CHECKOUT_INCOMPATIBLE: '仓库里有当前系统无法检出的文件（例如路径过长）。',
  WORKER_RESULT_INVALID: '仓库导入结果超出大小限制或校验失败，本次没有分析这个仓库，可以重试或换一个更小的仓库。',
  INGEST_FAILED: '仓库导入失败，本次没有分析这个仓库。',
  INGEST_RESULT_UNKNOWN: '仓库导入没有得到可用内容，请重试。',
}

export function ingestFailureText(code: string | null | undefined): string | null {
  if (!code) return null
  return INGEST_FAILURE_TEXT[code.trim()] ?? null
}

/** Repo-card note for a repo that the mechanism chapter could not explain. */
export function repoSkipText(reason: string | null | undefined): string {
  if (reason === 'snapshot_missing') return '这个仓库没有成功导入，本章未分析它。'
  if (reason && reason.startsWith('ingest:')) {
    const detail = ingestFailureText(reason.slice('ingest:'.length))
    return `这个仓库没有成功导入，本章未分析它。${detail ? `原因：${detail}` : ''}`
  }
  return '这个仓库的流程分析失败，本章未包含它。'
}

/** Plain-language text for repo-ingest failure codes; unknown codes return null. */
const INGEST_FAILURE_TEXT: Record<string, string> = {
  INGEST_CONTENT_LIMIT: '仓库过大：去掉文档、测试和第三方代码后，核心代码仍超过导入上限，无法分析。可以换一个更小的仓库，或在设置里调高仓库导入上限。',
  INGEST_TIMEOUT: '仓库下载超时，可能是网络较慢或仓库太大，请稍后重试。',
  INGEST_NOT_FOUND: '找不到这个仓库，请检查地址是否正确、仓库是否公开。',
  INGEST_FORBIDDEN: '没有权限读取这个仓库（可能是私有仓库或访问令牌无效）。',
  INGEST_INVALID: '仓库地址无效，请检查链接。',
  INGEST_TRANSIENT: '下载仓库时网络出错，请稍后重试。',
  INGEST_CHECKOUT_INCOMPATIBLE: '仓库里有当前系统无法检出的文件（例如路径过长）。',
  INGEST_RESULT_UNKNOWN: '仓库导入没有得到可用内容，请重试。',
}

export function ingestFailureText(code: string | null | undefined): string | null {
  if (!code) return null
  return INGEST_FAILURE_TEXT[code.trim()] ?? null
}

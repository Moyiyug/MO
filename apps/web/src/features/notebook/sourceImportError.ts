const IMPORT_ERRORS: Record<string, string> = {
  SOURCE_LIMIT: '笔记本的来源数量已达上限。',
  URL_INVALID: '请检查网页地址是否完整。',
  URL_BLOCKED: '只支持访问公开网页。',
  URL_TOO_LARGE: '网页超过可导入的大小。',
  URL_EMPTY: '网页没有可导入的正文。',
  FILE_TOO_LARGE: '文件超过可导入的大小。',
  FILE_UNSUPPORTED: '该文件格式暂不支持，请更换文件。',
  FILE_EMPTY: '文件没有可导入的正文。',
  FILE_UNREADABLE: '无法读取文件，请检查文件是否可打开。',
  PAPER_URL_INVALID: '请检查 arXiv 编号、DOI 或论文地址。',
  REPO_URL_INVALID: '请输入 GitHub 仓库地址。',
  REPO_NOT_FOUND: '未找到可公开访问的仓库。',
  REPO_NOT_IN_TASK: '这项任务已无此仓库，请重新选择。',
  REPO_RATE_LIMITED: 'GitHub 暂时限制了访问频率，请稍后再试。',
}

const NETWORK_CODES = /^(REPO|URL)_(FAKE_IP_BLOCKED|PROXY_UNREACHABLE|TIMEOUT|UNREACHABLE|FETCH_FAILED|BLOCKED|URL_BLOCKED)$/

export function isSourceNetworkFailure(code: string | undefined): boolean {
  return Boolean(code && NETWORK_CODES.test(code))
}

export function sourceImportError(code: string | undefined): string {
  if (!code) return '请检查来源信息，或稍后重试。'
  return IMPORT_ERRORS[code] ?? (isSourceNetworkFailure(code) ? '暂时无法读取来源，请检查网络后重试。' : '请检查来源信息，或稍后重试。')
}

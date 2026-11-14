// Settings fixtures contain only synthetic keys/status, never environment data.
export async function installSettingsFlows(page) {
  const state = page.__frontendAcceptance
  const at = '2026-11-13T00:00:00Z'
  const controls = { read: 200, write: 200, learningWrite: 200, keyTest: 200, networkDetect: 200, release: null }
  const reads = []
  const preferences = { lens: 'balanced', level: 'beginner', response_length: 'default', chat_mode: 'default', revision: 1 }
  const providers = [
    { provider: 'deepseek', label: 'DeepSeek', purpose: '研究与对话', required: true, testable: true, console_url: 'https://example.invalid/console', configured: true, source: 'settings', masked: '****0001', updated_at: at, env_fallback: true },
    { provider: 'qwen', label: '通义千问（阿里云百炼）', purpose: '仓库与论文向量检索；未配置时退回关键词检索', required: false, testable: true, console_url: 'https://example.invalid/console', configured: true, source: 'env', masked: '****0002', updated_at: null, env_fallback: true },
    { provider: 'kimi', label: 'Kimi（月之暗面）', purpose: '备用视觉能力', required: false, testable: true, console_url: 'https://example.invalid/console', configured: true, source: 'settings', masked: '****0003', updated_at: at, env_fallback: false },
    { provider: 'tavily', label: 'Tavily', purpose: '网页搜索', required: false, testable: false, console_url: 'https://example.invalid/console', configured: false, source: 'none', masked: null, updated_at: null, env_fallback: false },
    { provider: 'github', label: 'GitHub Token', purpose: '搜索与读取 GitHub 仓库', required: false, testable: true, console_url: 'https://example.invalid/console', configured: true, source: 'env', masked: '****0004', updated_at: null, env_fallback: true },
    { provider: 'semantic_scholar', label: 'Semantic Scholar', purpose: '论文检索与引用关系；未配置时仍可使用但容易限流', required: false, testable: true, console_url: 'https://example.invalid/console', configured: false, source: 'none', masked: null, updated_at: null, env_fallback: false },
    { provider: 'openalex', label: 'OpenAlex', purpose: '论文元数据检索与更高配额', required: false, testable: true, console_url: 'https://example.invalid/console', configured: true, source: 'settings', masked: '****0005', updated_at: at, env_fallback: false },
  ]
  const network = structuredClone(state.data.network)
  const networkReport = { checked_at: at, proxy_in_use: 'direct', fake_ip_detected: false, env_proxy: null, os_proxy: null, dns: [], local_proxies: [], targets: [{ id: 'fixture', label: '离线测试目标', purpose: '验证页面反馈', status: 'ok', latency_ms: 4, detail: '离线响应，没有实际联网', fake_ip: false }], recommendation: { mode: 'direct', proxy_url: '', trust_fake_ip: false, reason: '离线样本建议，尚未保存' } }
  const memories = Array.from({ length: 36 }, (_, index) => ({ id: `s5-memory-${index + 1}`, scope: index % 3 === 0 ? 'user' : index % 3 === 1 ? 'notebook' : 'project', scope_id: index % 3 === 0 ? null : `fixture-scope-${index % 3}`, kind: index % 2 ? 'fact' : 'preference', content: `${index + 1}：请说明研究范围和证据边界。${'保留可核查的观察，不把建议当作已经验证的事实。'.repeat(index === 0 ? 8 : 1)}`, source_ref: null, status: 'active', superseded_by: null, confidence: 1, created_at: at, updated_at: at }))
  const memorySettings = { retrieval: true, auto_extract: false }
  const models = { profiles: [{ id: 'fixture-thinking', provider: 'fixture', model_name: '离线推理模型', capabilities: { text: true, reasoning: true, vision: false, video: false, tool_calling: true, json_mode: true, long_context: true }, has_api_key: true, default_temperature: null }, { id: 'fixture-vision', provider: 'fixture', model_name: '离线视觉模型', capabilities: { text: true, reasoning: false, vision: true, video: false, tool_calling: false, json_mode: true, long_context: false }, has_api_key: false, default_temperature: null }], default_routes: { agent_turn: 'fixture-thinking', report_writer: 'fixture-thinking' }, roles: { thinking: 'fixture-thinking', fast: 'fixture-thinking', vision: 'fixture-vision', embedding: 'fixture-embedding' } }
  const sandbox = { available: true, os: 'Windows', backend: 'offline-fixture', enforcement: 'partial', effective_default_mode: 'read-only', shell: 'PowerShell', notes: ['离线状态样本；没有执行命令。'], network: { whitelist: ['example.invalid'], enforcement: 'partial' } }
  const json = (route, body, status = 200) => route.fulfill({ status, contentType: 'application/json', body: JSON.stringify(body) })
  const failure = (route, status) => json(route, status === 409 ? state.data.errors.conflict.body : state.data.errors.unavailable.body, status)
  await page.route(/^http:\/\/(?:127\.0\.0\.1|localhost):8000\/(?:api\/(?:settings|memory|models|meta)(?:\/|\?|$)|kernel\/sandbox)/, async route => {
    const request = route.request(), url = new URL(request.url()), path = url.pathname
    if (request.method() === 'GET') {
      reads.push(`${path}${url.search}`)
      if (controls.read !== 200) return failure(route, controls.read)
      if (path === '/api/settings/api-keys') return json(route, { providers })
      if (path === '/api/settings/network') return json(route, network)
      if (path === '/api/settings/learning-preferences') return json(route, preferences)
      if (path === '/api/models/capabilities') return json(route, models)
      if (path === '/kernel/sandbox') return json(route, sandbox)
      if (path === '/api/meta/defaults') return json(route, { permissions: { allow_web_search: false, allow_repo_clone: true, allow_smoke_test: false, allow_dependency_install: false, has_gpu: false, max_runtime_minutes: 30 } })
      if (path === '/api/memory') {
        const scope = url.searchParams.get('scope'), q = url.searchParams.get('q') ?? ''
        return json(route, { items: memories.filter(item => item.status === 'active' && (!scope || item.scope === scope) && (!q || item.content.includes(q))), settings: memorySettings })
      }
      return route.fallback()
    }
    const body = request.postData() ? request.postDataJSON() : null
    state.writes.push({ path, method: request.method(), body })
    const result = path === '/api/settings/learning-preferences' ? controls.learningWrite : path.endsWith('/test') ? controls.keyTest : path.endsWith('/detect') ? controls.networkDetect : controls.write
    if (result === 'lost') return route.abort('connectionreset')
    if (result === 'delayed') await new Promise(resolve => { controls.release = resolve })
    else if (result !== 200) return failure(route, result)
    if (path === '/api/settings/learning-preferences') {
      if (body.expected_revision !== preferences.revision) return failure(route, 409)
      const patch = { ...body }; delete patch.expected_revision
      Object.assign(preferences, patch, { revision: preferences.revision + 1 })
      return json(route, preferences)
    }
    if (path === '/api/settings/network/detect') return json(route, networkReport)
    if (path === '/api/settings/network') {
      Object.assign(network, body, { saved: true, updated_at: at })
      network.effective_proxy = network.mode === 'custom' ? network.proxy_url : network.mode === 'direct' ? null : network.env_proxy
      if (typeof network.trust_fake_ip === 'boolean') network.effective_trust_fake_ip = network.trust_fake_ip
      return json(route, network)
    }
    const provider = path.match(/^\/api\/settings\/api-keys\/([^/]+)(\/test)?$/)
    if (provider) {
      const item = providers.find(value => value.provider === provider[1])
      if (!item) return failure(route, 404)
      if (provider[2]) return json(route, { ok: true, status: 'ok', message: '离线测试响应；未调用供应商', latency_ms: 5 })
      if (request.method() === 'DELETE') Object.assign(item, { source: item.env_fallback ? 'env' : 'none', configured: item.env_fallback, masked: item.env_fallback ? '****0002' : null })
      else Object.assign(item, { configured: true, source: 'settings', masked: `****${body.api_key.slice(-4)}`, updated_at: at })
      return json(route, item)
    }
    if (path === '/api/memory/settings/current') { Object.assign(memorySettings, body); return json(route, memorySettings) }
    if (path === '/api/memory') {
      const item = { ...structuredClone(memories[0]), ...body, id: 's5-memory-new', scope: body.scope ?? 'user', scope_id: null }
      memories.unshift(item)
      return json(route, { op: 'add', item })
    }
    const memory = path.match(/^\/api\/memory\/(s5-memory-[^/]+)(\/restore)?$/)
    if (memory) {
      const item = memories.find(value => value.id === memory[1])
      if (!item) return failure(route, 404)
      if (memory[2]) item.status = 'active'
      else if (request.method() === 'DELETE') item.status = 'deleted'
      else item.content = body.content
      return json(route, request.method() === 'DELETE' ? { ok: true } : item)
    }
    state.unmatched.push(`${request.method()} ${path}`)
    return failure(route, 503)
  })
  return { controls, reads, preferences, providers, network, networkReport, memories, memorySettings, models, sandbox }
}

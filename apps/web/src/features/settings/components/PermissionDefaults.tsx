import { Database, Languages, ShieldCheck } from 'lucide-react'

export function PermissionDefaults() {
  return <section className="border-t-2 border-blue-700 pt-5" aria-labelledby="permission-defaults-title">
    <p className="font-mono text-xs uppercase text-blue-700">SAFE DEFAULTS / GUIDANCE</p>
    <div className="mt-2 flex flex-wrap items-center justify-between gap-3"><h2 id="permission-defaults-title" className="text-lg font-semibold">权限默认值指南</h2><span className="border border-amber-300 bg-amber-50 px-2 py-1 text-xs text-amber-900">指南，不是已保存设置</span></div>
    <div className="mt-4 grid gap-5 lg:grid-cols-3">
      <article className="border-l-2 border-blue-600 pl-4"><ShieldCheck className="h-5 w-5 text-blue-700" aria-hidden /><h3 className="mt-2 font-medium">任务权限</h3><ul className="mt-2 list-inside list-disc space-y-1 text-sm text-[var(--mo-ink-muted)]"><li>默认关闭 Web 搜索与 smoke test。</li><li>默认禁止安装依赖。</li><li>仓库读取仅用于已确认的任务输入。</li><li>高风险动作仍由服务端审批门禁控制。</li></ul></article>
      <article className="border-l-2 border-emerald-600 pl-4"><Languages className="h-5 w-5 text-emerald-700" aria-hidden /><h3 className="mt-2 font-medium">报告语言</h3><p className="mt-2 text-sm text-[var(--mo-ink-muted)]">报告语言在创建任务时选择，并跟随该任务的版本化产物；本页不改写已有任务。</p></article>
      <article className="border-l-2 border-slate-500 pl-4"><Database className="h-5 w-5 text-slate-700" aria-hidden /><h3 className="mt-2 font-medium">数据存储</h3><p className="mt-2 text-sm text-[var(--mo-ink-muted)]">本地 UI 草稿可保留在浏览器；任务、审批、证据、研究产物与报告以服务端数据库为真相源。</p></article>
    </div>
  </section>
}

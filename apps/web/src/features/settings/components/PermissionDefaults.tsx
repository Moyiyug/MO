import { Database, Languages, ShieldCheck } from 'lucide-react'

export function PermissionDefaults({ part }: { part: 'permissions' | 'data' }) {
  return (
    <>
      {part === 'permissions' ? (
      <section id="settings-permissions" className="m3-settings-section mo-settings-section" aria-labelledby="permission-defaults-title">
        <div className="m3-settings-head">
          <h2 id="permission-defaults-title" className="m3-settings-h2">权限默认值指南</h2>
          <span className="m3-badge">指南，不是已保存设置</span>
        </div>
        <p className="m3-settings-lead">新建研究任务时的保守默认值，可在每个任务的「高级设置」里调整。</p>
        <div className="m3-card m3-settings-card">
          <div className="m3-settings-row m3-settings-row--top">
            <span className="m3-lead m3-lead--sm m3-hue-green" aria-hidden><ShieldCheck /></span>
            <div className="min-w-0 flex-1">
              <h3 className="m3-settings-row-title">任务权限</h3>
              <ul className="m3-settings-bullets">
                <li>默认关闭 Web 搜索与 smoke test。</li>
                <li>默认禁止安装依赖。</li>
                <li>仓库读取仅用于已确认的任务输入。</li>
                <li>高风险动作仍由服务端审批门禁控制。</li>
              </ul>
            </div>
          </div>
          <div className="m3-settings-row m3-settings-row--top">
            <span className="m3-lead m3-lead--sm m3-hue-blue" aria-hidden><Languages /></span>
            <div className="min-w-0 flex-1">
              <h3 className="m3-settings-row-title">报告语言</h3>
              <p className="m3-settings-row-sub">报告语言在创建任务时选择，并跟随该任务的版本化产物；本页不改写已有任务。</p>
            </div>
          </div>
        </div>
      </section>
      ) : null}
      {part === 'data' ? (
      <section id="settings-data" className="m3-settings-section" aria-labelledby="settings-data-title">
        <h2 id="settings-data-title" className="m3-settings-h2">数据与存储</h2>
        <div className="m3-card m3-settings-card">
          <div className="m3-settings-row m3-settings-row--top">
            <span className="m3-lead m3-lead--sm m3-hue-rose" aria-hidden><Database /></span>
            <div className="min-w-0 flex-1">
              <h3 className="m3-settings-row-title">数据存储</h3>
              <p className="m3-settings-row-sub">本地 UI 草稿可保留在浏览器；任务、审批、证据、研究产物与报告以服务端数据库为真相源。</p>
            </div>
          </div>
        </div>
      </section>
      ) : null}
    </>
  )
}

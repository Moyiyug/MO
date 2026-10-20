import { Database, Languages, ShieldCheck } from 'lucide-react'

export function PermissionDefaults() {
  return (
    <section className="mo-settings-section" aria-labelledby="permission-defaults-title">
      <div className="mo-settings-section-head">
        <h2 id="permission-defaults-title">权限默认值指南</h2>
        <span className="mo-settings-tag">指南，不是已保存设置</span>
      </div>
      <div className="mo-guide-grid">
        <article className="mo-guide-card tone-blue">
          <span className="mo-guide-icon" aria-hidden="true"><ShieldCheck /></span>
          <h3>任务权限</h3>
          <ul>
            <li>默认关闭 Web 搜索与 smoke test。</li>
            <li>默认禁止安装依赖。</li>
            <li>仓库读取仅用于已确认的任务输入。</li>
            <li>高风险动作仍由服务端审批门禁控制。</li>
          </ul>
        </article>
        <article className="mo-guide-card tone-green">
          <span className="mo-guide-icon" aria-hidden="true"><Languages /></span>
          <h3>报告语言</h3>
          <p>报告语言在创建任务时选择，并跟随该任务的版本化产物；本页不改写已有任务。</p>
        </article>
        <article className="mo-guide-card tone-note">
          <span className="mo-guide-icon" aria-hidden="true"><Database /></span>
          <h3>数据存储</h3>
          <p>本地 UI 草稿可保留在浏览器；任务、审批、证据、研究产物与报告以服务端数据库为真相源。</p>
        </article>
      </div>
    </section>
  )
}

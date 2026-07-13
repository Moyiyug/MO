import { Link } from 'react-router-dom'
import { routePaths } from '../routePaths'

export function PlannedRoutePage() {
  return (
    <section
      className="mo-blueprint-panel mx-auto my-8 max-w-2xl space-y-4 p-6"
      aria-labelledby="planned-route-title"
    >
      <p className="text-sm font-semibold text-blue-700">工作台迁移中</p>
      <h1 id="planned-route-title" className="text-2xl font-semibold text-slate-950">
        此页面正在迁移
      </h1>
      <p className="text-sm leading-6 text-slate-600">
        这个入口正在接入新的 MO 工作台，目前不会展示尚未完成的能力。
      </p>
      <div className="flex flex-wrap gap-3">
        <Link className="font-semibold text-blue-700 underline" to={routePaths.agent.new()}>
          前往 Agent
        </Link>
        <Link className="font-semibold text-blue-700 underline" to={routePaths.tasks.list()}>
          查看研究任务
        </Link>
      </div>
    </section>
  )
}

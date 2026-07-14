import { Link, isRouteErrorResponse, useRouteError } from 'react-router-dom'
import { routePaths } from '../routePaths'

const GENERIC_ERROR_COPY = {
  title: '页面暂时无法加载',
  detail: '请稍后重试，或返回其他工作区继续使用。',
}

function getRouteErrorCopy(error: unknown) {
  if (!isRouteErrorResponse(error)) {
    return GENERIC_ERROR_COPY
  }

  if (error.status === 404) {
    return {
      title: '没有找到这个页面',
      detail: '它可能已被移动、归档，或链接已经失效。',
    }
  }

  if (error.status === 409) {
    return {
      title: '当前状态暂时无法继续',
      detail: '请返回工作区刷新状态，再根据页面提示继续。',
    }
  }

  return GENERIC_ERROR_COPY
}

export function RouteErrorPage() {
  const copy = getRouteErrorCopy(useRouteError())

  return (
    <section
      className="mo-blueprint-panel mx-auto my-8 max-w-2xl space-y-4 p-6"
      aria-labelledby="route-error-title"
    >
      <p className="text-sm font-semibold text-red-700">无法打开当前内容</p>
      <h1 id="route-error-title" className="text-2xl font-semibold text-slate-950">
        {copy.title}
      </h1>
      <p className="text-sm leading-6 text-slate-600">{copy.detail}</p>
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

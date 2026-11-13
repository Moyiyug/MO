import { AlertCircle, NotebookTabs, SearchX } from 'lucide-react'
import { Link, isRouteErrorResponse, useRouteError } from 'react-router-dom'
import { routePaths } from '../routePaths'

const GENERIC_ERROR_COPY = {
  title: '页面暂时无法加载',
  detail: '请稍后重试，或返回其他工作区继续使用。',
}

function getRouteErrorCopy(error: unknown) {
  if (!isRouteErrorResponse(error) && !(error instanceof Response)) {
    return GENERIC_ERROR_COPY
  }

  if (error.status === 404) {
    return {
      title: '没有找到这个页面',
      detail: '它可能已被移动、归档，或链接已经失效。',
    }
  }

  if (error.status === 401 || error.status === 403) {
    return {
      title: '无法访问此页面',
      detail: '请确认你有权访问此内容，或返回其他工作区。',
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
  const error = useRouteError()
  const copy = getRouteErrorCopy(error)
  const status = isRouteErrorResponse(error) || error instanceof Response ? error.status : null

  return (
    <section className="m3-state m3-route-state" aria-labelledby="route-error-title">
      <span className="m3-state-icon m3-state-icon--error" aria-hidden="true">
        {status === 404 ? <SearchX /> : <AlertCircle />}
      </span>
      <p className="m3-state-code">{status === 404 ? '404 · 无法打开当前内容' : '无法打开当前内容'}</p>
      <h1 id="route-error-title" className="m3-state-title">
        {copy.title}
      </h1>
      <p className="m3-state-desc">{copy.detail}</p>
      <div className="m3-state-actions">
        <Link className="m3-btn m3-btn--filled" to={routePaths.agent.new()}>
          <NotebookTabs aria-hidden="true" />
          前往 Agent
        </Link>
        <Link className="m3-btn m3-btn--outlined" to={routePaths.tasks.list()}>
          查看研究任务
        </Link>
      </div>
    </section>
  )
}

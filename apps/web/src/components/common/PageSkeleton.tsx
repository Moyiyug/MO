export type PageSkeletonVariant = 'report' | 'timeline'

function Bar({ width }: { width: string }) {
  return <i className="mo-skeleton-bar" style={{ width }} />
}

function ReportSkeleton() {
  return (
    <div className="mo-report-reader-layout" aria-hidden>
      <div className="mo-skeleton-region">
        {['70%', '55%', '64%', '48%', '60%', '42%'].map((width) => <Bar key={width} width={width} />)}
      </div>
      <div className="mo-skeleton-region">
        <Bar width="46%" />
        {['96%', '92%', '88%', '94%', '80%', '90%', '76%', '84%'].map((width) => <Bar key={width} width={width} />)}
      </div>
      <div className="mo-skeleton-region">
        <Bar width="100%" />
        <Bar width="72%" />
        <Bar width="64%" />
      </div>
    </div>
  )
}

function TimelineSkeleton() {
  return (
    <ol className="mo-skeleton-timeline" aria-hidden>
      {['78%', '64%', '82%', '58%', '70%'].map((width) => (
        <li key={width} className="mo-skeleton-row">
          <i className="mo-skeleton-dot" />
          <Bar width={width} />
          <Bar width="42%" />
        </li>
      ))}
    </ol>
  )
}

export function PageSkeleton({ variant }: { variant: PageSkeletonVariant }) {
  return (
    <div role="status" aria-live="polite" className={`mo-skeleton mo-skeleton--${variant}`}>
      <span className="sr-only">正在加载</span>
      {variant === 'report' ? <ReportSkeleton /> : <TimelineSkeleton />}
    </div>
  )
}

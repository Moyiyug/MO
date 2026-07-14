export function RoutePendingPage() {
  return (
    <section
      className="mo-blueprint-panel mx-auto my-8 max-w-2xl space-y-2 p-6"
      role="status"
      aria-live="polite"
    >
      <h1 className="text-xl font-semibold text-slate-950">正在加载工作区</h1>
      <p className="text-sm leading-6 text-slate-600">正在读取所需数据，请稍候。</p>
    </section>
  )
}

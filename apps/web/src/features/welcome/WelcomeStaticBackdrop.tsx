/** 蓝图装饰加载前/失败时的轻量 CSS 兜底：一条纵轴、一条横轴和几个刻度块。 */
export function WelcomeStaticBackdrop() {
  return (
    <div
      className="mo-welcome-static-backdrop pointer-events-none absolute inset-0 overflow-hidden"
      data-testid="welcome-static-backdrop"
      aria-hidden="true"
    >
      <div className="absolute inset-y-[6%] right-[26%] w-px bg-[var(--mo-cobalt)]/40" />
      <div className="absolute right-[4%] top-[52%] h-px w-[48%] bg-[var(--mo-cobalt)]/40" />
      <div className="absolute right-[14%] top-[18%] size-4 bg-[var(--mo-op-ink)]" />
      <div className="absolute right-[10%] top-[18%] size-4 bg-[var(--mo-cobalt)]" />
      <div className="absolute bottom-[18%] right-[30%] size-2 bg-[var(--mo-cobalt)]" />
    </div>
  )
}

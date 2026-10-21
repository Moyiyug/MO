/** Short Chinese relative time for list rows and headers: 刚刚 / 12 分钟前 / 3 小时前 / 10月20日. */
export function relativeTimeZh(iso: string | null | undefined, now: number = Date.now()): string {
  if (!iso) return ''
  const t = Date.parse(iso)
  if (Number.isNaN(t)) return ''
  const diff = Math.max(0, now - t)
  const min = Math.floor(diff / 60_000)
  if (min < 1) return '刚刚'
  if (min < 60) return `${min} 分钟前`
  const hours = Math.floor(min / 60)
  if (hours < 24) return `${hours} 小时前`
  const d = new Date(t)
  return `${d.getMonth() + 1}月${d.getDate()}日`
}

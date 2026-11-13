// Standalone controls only; inline prose links are checked by the reading cases.
export async function inspectTouchTargets(page, scope) {
  await page.evaluate(async () => {
    await document.fonts.ready
    await Promise.all(document.getAnimations().filter(animation => animation.effect?.getTiming().iterations !== Infinity).map(animation => animation.finished.catch(() => {})))
  })
  const targets = await scope.evaluate(root => [...root.querySelectorAll('button, input, select, textarea, summary, a.m3-btn, a.ui-btn, [role="button"], [role="radio"], [role="checkbox"], .cp-row[tabindex]')].filter(el => el.getClientRects().length && !el.closest('[hidden]') && !el.matches('.cp-cite')).map(el => {
    let target = el
    if (el.matches('input[type="checkbox"],input[type="radio"]') && el.labels?.length) target = [...el.labels].sort((a, b) => b.getBoundingClientRect().width - a.getBoundingClientRect().width)[0]
    const rect = target.getBoundingClientRect()
    return { label: el.getAttribute('aria-label') ?? el.textContent?.slice(0, 35) ?? el.tagName, width: rect.width, height: rect.height, x: rect.x, right: rect.right, viewport: innerWidth }
  }))
  return { targets, failures: targets.filter(target => target.width < 47.9 || target.height < 47.9 || target.x < -1 || target.right > target.viewport + 1) }
}

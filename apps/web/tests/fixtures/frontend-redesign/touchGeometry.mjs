// Standalone controls only; inline prose links are checked by the reading cases.
export async function settleReadingSurface(page) {
  await page.evaluate(async () => {
    await document.fonts.ready
    await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))
    await Promise.all(document.getAnimations().filter(animation => animation.effect?.getTiming().iterations !== Infinity).map(animation => animation.finished.catch(() => {})))
  })
}

export async function inspectTouchTargets(page, scope, extraSelector = '') {
  await settleReadingSurface(page)
  const targets = await scope.evaluate((root, extra) => [...root.querySelectorAll('button, input, select, textarea, summary, a.m3-btn, a.ui-btn, [role="button"], [role="radio"], [role="checkbox"], .cp-row[tabindex]' + (extra ? `, ${extra}` : ''))].filter(el => {
    if (!el.getClientRects().length || el.closest('[hidden]') || el.matches('.cp-cite')) return false
    for (let ancestor = el.parentElement; ancestor; ancestor = ancestor.parentElement) {
      if (ancestor.matches('details:not([open])') && !ancestor.querySelector(':scope > summary')?.contains(el)) return false
    }
    return true
  }).map(el => {
    let target = el
    if (el.matches('input[type="checkbox"],input[type="radio"]') && el.labels?.length) target = [...el.labels].sort((a, b) => b.getBoundingClientRect().width - a.getBoundingClientRect().width)[0]
    const rect = target.getBoundingClientRect()
    return { label: el.getAttribute('aria-label') ?? el.textContent?.slice(0, 35) ?? el.tagName, width: rect.width, height: rect.height, x: rect.x, right: rect.right, viewport: innerWidth }
  }), extraSelector)
  return { targets, failures: targets.filter(target => target.width < 47.9 || target.height < 47.9 || target.x < -1 || target.right > target.viewport + 1) }
}

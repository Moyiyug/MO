import { useLayoutEffect, useRef, useState, type UIEvent } from 'react'

const BOTTOM_TOLERANCE = 2

/** Chat can unmount when Guided Learning takes over the main panel. Keep the user's position across that switch. */
export function useChatFollow(active: boolean) {
  const scroller = useRef<HTMLDivElement>(null)
  const position = useRef({ following: true, top: 0 })
  const [following, setFollowing] = useState(true)

  useLayoutEffect(() => {
    const node = scroller.current
    const content = node?.firstElementChild
    if (!active || !node || !content) return

    node.scrollTop = position.current.following ? node.scrollHeight : position.current.top
    const follow = () => {
      if (position.current.following && node.clientHeight > 0) node.scrollTop = node.scrollHeight
    }
    const observer = typeof ResizeObserver === 'undefined' ? undefined : new ResizeObserver(follow)
    observer?.observe(content)
    observer?.observe(node)
    return () => observer?.disconnect()
  }, [active])

  const onScroll = (event: UIEvent<HTMLDivElement>) => {
    const node = event.currentTarget
    if (!node.clientHeight) return
    const atBottom = node.scrollHeight - node.clientHeight - node.scrollTop <= BOTTOM_TOLERANCE
    position.current = { following: atBottom, top: node.scrollTop }
    setFollowing(atBottom)
  }

  const jumpToLatest = () => {
    const node = scroller.current
    if (!node) return
    node.scrollTop = node.scrollHeight
    position.current = { following: true, top: node.scrollTop }
    setFollowing(true)
    node.focus({ preventScroll: true })
  }

  return { scroller, following, onScroll, jumpToLatest }
}

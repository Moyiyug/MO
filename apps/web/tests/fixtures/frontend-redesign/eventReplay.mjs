// Deterministic frontend-only conversation events. Every other request still uses installOffline.
export async function installEventReplay(page) {
  await page.addInitScript(() => {
    const NativeEventSource = window.EventSource
    const streams = []
    const replay = {
      maximumLive: 0,
      emit(event) {
        for (const stream of streams) {
          if (stream.readyState === 1 && stream.conversationId === event.conversation_id) {
            stream.dispatchEvent(new MessageEvent(event.event_type, { data: JSON.stringify(event) }))
          }
        }
      },
      live() { return streams.filter(stream => stream.readyState !== 2).length },
    }
    window.__offlineConversationReplay = replay
    window.EventSource = class OfflineEventSource extends EventTarget {
      static CONNECTING = 0; static OPEN = 1; static CLOSED = 2
      CONNECTING = 0; OPEN = 1; CLOSED = 2
      readyState = 0; withCredentials = false; onopen = null; onerror = null; onmessage = null
      constructor(url, options) {
        super()
        const match = new URL(url, location.href).pathname.match(/^\/api\/conversations\/([^/]+)\/events$/)
        if (!match) return new NativeEventSource(url, options)
        this.url = String(url)
        this.conversationId = decodeURIComponent(match[1])
        streams.push(this)
        replay.maximumLive = Math.max(replay.maximumLive, replay.live())
        setTimeout(() => {
          if (this.readyState !== 0) return
          this.readyState = 1
          const event = new Event('open')
          this.onopen?.(event)
          this.dispatchEvent(event)
        }, 0)
      }
      close() { this.readyState = 2 }
    }
  })
}

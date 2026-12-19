/** Live updates over a WebSocket. */

import { useEffect, useState } from 'react'
import { socketUrl } from './api'
import { invalidate } from './query'

const MAX_RETRY_MS = 30_000

/** Refresh the screen when the server reports a change. Returns whether the connection is up. */
export function useLiveUpdates(): boolean {
  const [connected, setConnected] = useState(false)

  useEffect(() => {
    let stopped = false
    let socket: WebSocket | null = null
    let retryDelay = 1000
    let retryTimer: ReturnType<typeof setTimeout> | undefined
    let refreshTimer: ReturnType<typeof setTimeout> | undefined
    let connectedBefore = false

    // One agent run sends several events. Refresh once for all of them.
    const refreshSoon = () => {
      clearTimeout(refreshTimer)
      refreshTimer = setTimeout(invalidate, 300)
    }

    const retryLater = () => {
      if (stopped) return
      setConnected(false)
      retryTimer = setTimeout(connect, retryDelay)
      retryDelay = Math.min(retryDelay * 2, MAX_RETRY_MS)
    }

    async function connect() {
      let url: string
      try {
        url = await socketUrl()
      } catch {
        retryLater()
        return
      }
      if (stopped) return
      socket = new WebSocket(url)
      socket.onmessage = (event: MessageEvent<string>) => {
        const message = JSON.parse(event.data) as { type: string }
        if (message.type === 'connection') {
          setConnected(true)
          retryDelay = 1000
          // Catch up on whatever happened while the connection was down.
          if (connectedBefore) refreshSoon()
          connectedBefore = true
        } else {
          refreshSoon()
        }
      }
      socket.onclose = retryLater
    }

    void connect()
    return () => {
      stopped = true
      clearTimeout(retryTimer)
      clearTimeout(refreshTimer)
      socket?.close()
    }
  }, [])

  return connected
}

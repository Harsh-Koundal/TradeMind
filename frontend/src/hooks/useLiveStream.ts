import { useCallback, useEffect, useRef, useState } from 'react'
import type { LiveStreamSnapshot } from '../types/trading'

export type StreamConnectionState = 'connecting' | 'connected' | 'reconnecting' | 'offline'

export interface UseLiveStreamResult {
  snapshot: LiveStreamSnapshot | null
  state: StreamConnectionState
  requestRefresh: () => void
}

function buildWebSocketUrl(): string {
  const proto = window.location.protocol === 'https:' ? 'wss:' : 'ws:'
  return `${proto}//${window.location.host}/api/v1/ws/stream`
}

export function useLiveStream(enabled = true): UseLiveStreamResult {
  const [snapshot, setSnapshot] = useState<LiveStreamSnapshot | null>(null)
  const [state, setState] = useState<StreamConnectionState>(enabled ? 'connecting' : 'offline')
  const socketRef = useRef<WebSocket | null>(null)
  const retryTimerRef = useRef<number | null>(null)
  const attemptRef = useRef<number>(0)

  const requestRefresh = useCallback(() => {
    const ws = socketRef.current
    if (ws && ws.readyState === WebSocket.OPEN) {
      ws.send('refresh')
    }
  }, [])

  useEffect(() => {
    if (!enabled || typeof WebSocket === 'undefined') {
      return
    }

    let cancelled = false

    const connect = () => {
      if (cancelled) return
      let ws: WebSocket
      try {
        ws = new WebSocket(buildWebSocketUrl())
      } catch {
        setState('offline')
        return
      }
      socketRef.current = ws

      ws.onopen = () => {
        if (cancelled) return
        attemptRef.current = 0
        setState('connected')
      }

      ws.onmessage = (event) => {
        if (cancelled) return
        try {
          const parsed = JSON.parse(String(event.data)) as LiveStreamSnapshot
          if (parsed && parsed.type === 'snapshot') {
            setSnapshot(parsed)
          }
        } catch {
          // Ignore malformed frame safely; REST polling remains available.
        }
      }

      ws.onclose = () => {
        if (cancelled) return
        socketRef.current = null
        attemptRef.current += 1
        const delayMs = Math.min(15000, 1000 * 2 ** Math.min(attemptRef.current, 4))
        setState(attemptRef.current >= 4 ? 'offline' : 'reconnecting')
        retryTimerRef.current = window.setTimeout(connect, delayMs)
      }

      ws.onerror = () => {
        ws.close()
      }
    }

    connect()

    return () => {
      cancelled = true
      if (retryTimerRef.current !== null) {
        window.clearTimeout(retryTimerRef.current)
      }
      if (socketRef.current) {
        socketRef.current.close()
        socketRef.current = null
      }
    }
  }, [enabled])

  return { snapshot, state, requestRefresh }
}

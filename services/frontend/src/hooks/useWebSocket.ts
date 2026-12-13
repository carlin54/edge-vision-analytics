import { useEffect, useRef, useState } from 'react'
import { wsUrl } from '@/lib/api'
import { createLogger } from '@/lib/logger'

const logger = createLogger('useWebSocket')

/**
 * Subscribe to a backend WebSocket. Reconnects after 3s on drop, but not after
 * unmount (the previous version reconnected forever from unmounted pages, and
 * re-opened the socket whenever an inline onMessage callback changed).
 */
export function useWebSocket<T>(path: string | null, onMessage?: (data: T) => void) {
  const [lastMessage, setLastMessage] = useState<T | null>(null)
  const [connected, setConnected] = useState(false)
  const onMessageRef = useRef(onMessage)
  onMessageRef.current = onMessage

  useEffect(() => {
    if (!path) return
    let ws: WebSocket | null = null
    let retry: ReturnType<typeof setTimeout> | undefined
    let disposed = false

    const connect = () => {
      logger.debug('Connecting', { path })
      ws = new WebSocket(wsUrl(path))
      ws.onopen = () => {
        logger.info('Connected', { path })
        setConnected(true)
      }
      ws.onclose = () => {
        setConnected(false)
        if (!disposed) retry = setTimeout(connect, 3000)
      }
      ws.onerror = (event) => {
        logger.error('WebSocket error', { path, event })
        ws?.close()
      }
      ws.onmessage = (event) => {
        const data = JSON.parse(event.data) as T
        setLastMessage(data)
        onMessageRef.current?.(data)
      }
    }
    connect()
    return () => {
      disposed = true
      clearTimeout(retry)
      ws?.close()
    }
  }, [path])

  return { lastMessage, connected }
}

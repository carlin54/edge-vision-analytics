import { useEffect, useRef, useCallback, useState } from 'react'
import { wsUrl } from '@/lib/api'
import { createLogger } from '@/lib/logger'

const logger = createLogger('useWebSocket')

export function useWebSocket<T>(path: string | null, onMessage?: (data: T) => void) {
  const wsRef = useRef<WebSocket | null>(null)
  const [lastMessage, setLastMessage] = useState<T | null>(null)
  const [connected, setConnected] = useState(false)

  const connect = useCallback(() => {
    if (!path) return
    logger.debug('Connecting', { path })
    const ws = new WebSocket(wsUrl(path))
    wsRef.current = ws

    ws.onopen = () => {
      logger.info('Connected', { path })
      setConnected(true)
    }
    ws.onclose = () => {
      logger.info('Disconnected', { path })
      setConnected(false)
      setTimeout(connect, 3000)
    }
    ws.onerror = (event) => {
      logger.error('WebSocket error', { path, event })
      ws.close()
    }
    ws.onmessage = (event) => {
      const data = JSON.parse(event.data) as T
      logger.debug('Message received', { path, data })
      setLastMessage(data)
      onMessage?.(data)
    }
  }, [path, onMessage])

  useEffect(() => {
    if (!path) return
    connect()
    return () => {
      logger.debug('Cleanup: closing WebSocket', { path })
      wsRef.current?.close()
    }
  }, [connect, path])

  return { lastMessage, connected }
}

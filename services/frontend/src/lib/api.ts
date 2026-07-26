import { createLogger } from '@/lib/logger'

const logger = createLogger('api')

const API_URL = import.meta.env.VITE_API_URL || 'http://localhost:8080'
const WS_URL = import.meta.env.VITE_WS_URL || 'ws://localhost:8080'

export async function apiFetch<T>(path: string, init?: RequestInit): Promise<T> {
  const method = init?.method || 'GET'
  logger.debug(`${method} ${path}`)
  try {
    const res = await fetch(`${API_URL}${path}`, {
      headers: { 'Content-Type': 'application/json', ...init?.headers },
      ...init,
    })
    if (!res.ok) {
      const errorText = await res.text()
      logger.error(`${method} ${path} failed`, { status: res.status, body: errorText })
      throw new Error(`API ${res.status}: ${errorText}`)
    }
    logger.debug(`${method} ${path} responded`, { status: res.status })
    return res.json()
  } catch (err) {
    if (!(err instanceof Error && err.message.startsWith('API '))) {
      logger.error(`${method} ${path} network error`, err)
    }
    throw err
  }
}

export function wsUrl(path: string): string {
  return `${WS_URL}${path}`
}

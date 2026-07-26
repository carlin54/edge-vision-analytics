type LogLevel = 'debug' | 'info' | 'warn' | 'error'

const LEVEL_PRIORITY: Record<LogLevel, number> = {
  debug: 0,
  info: 1,
  warn: 2,
  error: 3,
}

const configuredLevel: LogLevel = (import.meta.env.VITE_LOG_LEVEL as LogLevel) || 'debug'

function shouldLog(level: LogLevel): boolean {
  return LEVEL_PRIORITY[level] >= LEVEL_PRIORITY[configuredLevel]
}

export function createLogger(module: string) {
  return {
    debug(message: string, data?: unknown) {
      if (shouldLog('debug')) {
        console.debug(`[${new Date().toISOString()}] [DEBUG] [${module}]`, message, data !== undefined ? data : '')
      }
    },
    info(message: string, data?: unknown) {
      if (shouldLog('info')) {
        console.info(`[${new Date().toISOString()}] [INFO] [${module}]`, message, data !== undefined ? data : '')
      }
    },
    warn(message: string, data?: unknown) {
      if (shouldLog('warn')) {
        console.warn(`[${new Date().toISOString()}] [WARN] [${module}]`, message, data !== undefined ? data : '')
      }
    },
    error(message: string, data?: unknown) {
      if (shouldLog('error')) {
        console.error(`[${new Date().toISOString()}] [ERROR] [${module}]`, message, data !== undefined ? data : '')
      }
    },
  }
}

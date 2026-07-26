const { WebSocketServer } = require('ws')
const { spawn } = require('child_process')

// --- Inline logger with level support ---
const LEVELS = { error: 0, warn: 1, info: 2, debug: 3 }
const LOG_LEVEL = (process.env.LOG_LEVEL || 'info').toLowerCase()
const currentLevel = LEVELS[LOG_LEVEL] !== undefined ? LEVELS[LOG_LEVEL] : LEVELS.info

function log(level, msg, meta) {
  if (LEVELS[level] === undefined || LEVELS[level] > currentLevel) return
  const timestamp = new Date().toISOString()
  const prefix = `[${timestamp}] [${level.toUpperCase()}] [rtsp-relay]`
  if (meta) {
    console.log(`${prefix} ${msg}`, JSON.stringify(meta))
  } else {
    console.log(`${prefix} ${msg}`)
  }
}

// --- Server setup ---
const PORT = process.env.PORT || 9999

const wss = new WebSocketServer({ port: PORT })
log('info', `WebSocket server listening on port ${PORT}`)

wss.on('connection', (ws, req) => {
  const remoteAddr = req.socket.remoteAddress
  const url = new URL(req.url, `http://localhost:${PORT}`)
  const rtspUrl = url.searchParams.get('url')

  log('debug', 'New connection', { remoteAddr, rtspUrl })

  if (!rtspUrl) {
    log('warn', 'Missing ?url= parameter, closing connection', { remoteAddr })
    ws.close(4000, 'Missing ?url= parameter')
    return
  }

  const ffmpeg = spawn('ffmpeg', [
    '-rtsp_transport', 'tcp',
    '-i', rtspUrl,
    '-f', 'mpegts',
    '-codec:v', 'mpeg1video',
    '-b:v', '1000k',
    '-r', '30',
    '-',
  ])

  log('debug', 'ffmpeg spawned', { pid: ffmpeg.pid, rtspUrl })

  ffmpeg.stdout.on('data', (data) => {
    if (ws.readyState === ws.OPEN) {
      ws.send(data)
    }
  })

  ffmpeg.stderr.on('data', (data) => {
    const text = data.toString().slice(0, 200)
    log('debug', `ffmpeg stderr: ${text}`)
  })

  ffmpeg.on('close', (code) => {
    log('info', 'ffmpeg process closed', { pid: ffmpeg.pid, exitCode: code })
    ws.close()
  })

  ws.on('close', () => {
    log('debug', 'WebSocket closed', { remoteAddr, pid: ffmpeg.pid })
    ffmpeg.kill('SIGTERM')
  })

  ws.on('error', (err) => {
    log('error', 'WebSocket error', { remoteAddr, pid: ffmpeg.pid, error: err.message })
    ffmpeg.kill('SIGTERM')
  })
})

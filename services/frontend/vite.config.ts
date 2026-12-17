import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import path from 'path'

export default defineConfig({
  plugins: [react()],
  resolve: {
    alias: {
      '@': path.resolve(__dirname, './src'),
    },
  },
  server: {
    host: '0.0.0.0',
    port: 5173,
  },
  // The SIT browser reaches the preview server by its compose service name.
  preview: {
    allowedHosts: ['frontend', 'localhost', '127.0.0.1'],
  },
})

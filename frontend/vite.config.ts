import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// In dev, the UI runs on :5173 and forwards API + media calls to the backend on :8787.
export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: {
      '/api': { target: 'http://127.0.0.1:8787', ws: true },
      '/media': 'http://127.0.0.1:8787',
    },
  },
})

import { defineConfig, loadEnv } from 'vite'
import react from '@vitejs/plugin-react'

// In development the UI runs on Vite (http://localhost:5173) and /api calls go
// to the backend on port 8765, or wherever RVC_BACKEND points (for a second
// backend with its own projects folder). `npm run build` writes dist/, which
// the backend serves directly.
export default defineConfig(({ mode }) => ({
  plugins: [react()],
  server: {
    proxy: {
      '/api': loadEnv(mode, '.', 'RVC_').RVC_BACKEND || 'http://127.0.0.1:8765',
    },
  },
}))

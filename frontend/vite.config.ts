import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// In development the UI runs on Vite (http://localhost:5173) and /api calls go
// to the backend on port 8765. `npm run build` writes dist/, which the backend
// serves directly.
export default defineConfig({
  plugins: [react()],
  server: {
    proxy: {
      '/api': 'http://127.0.0.1:8765',
    },
  },
})

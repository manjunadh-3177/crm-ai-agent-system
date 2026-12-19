import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

const backend = process.env.BACKEND_URL ?? 'http://127.0.0.1:8000'

export default defineConfig({
  plugins: [react()],
  server: {
    // The same paths that nginx forwards in production, so the app always uses its own origin.
    proxy: {
      '/api': backend,
      '/health': backend,
      '/unsubscribe': backend,
      '/ws': { target: backend, ws: true },
    },
  },
})

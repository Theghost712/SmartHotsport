import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// The dashboard is served from the same domain as the API (SDD 12.3), so in
// development the API is proxied rather than called cross-origin.
const backend = 'http://127.0.0.1:8000'

export default defineConfig({
  plugins: [react()],
  server: {
    proxy: {
      '/api': { target: backend, changeOrigin: false },
      '/d/': { target: backend, changeOrigin: false },
    },
  },
})

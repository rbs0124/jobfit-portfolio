import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'

const apiProxy = {
  '/api': {
    target: 'http://127.0.0.1:8001',
    changeOrigin: true,
    rewrite: (path) => path.replace(/^\/api/, ''),
  },
}

export default defineConfig({
  plugins: [react(), tailwindcss()],
  server: {
    proxy: { ...apiProxy },
  },
  /** `npm run preview`에서도 /api → 백엔드로 넘김 (없으면 프리셋 등이 404 Not Found) */
  preview: {
    proxy: { ...apiProxy },
  },
})

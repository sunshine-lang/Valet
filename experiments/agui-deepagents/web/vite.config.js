import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'

const proxy = { '/api/agent': 'http://127.0.0.1:8311' }
export default defineConfig({
  plugins: [vue()],
  server: { host: '127.0.0.1', port: 5311, strictPort: true, proxy },
  preview: { host: '127.0.0.1', port: 5311, strictPort: true, proxy },
})

import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'
import path from 'path'

export default defineConfig({
  plugins: [react(), tailwindcss()],
  resolve: {
    alias: {
      '@': path.resolve(__dirname, './src'),
    },
  },
  server: {
    host: true,
    port: 12041,
    proxy: {
      '/api': {
        // 127.0.0.1, not localhost: on Windows "localhost" tries IPv6 (::1)
        // first, the backend listens on IPv4, and every API call waited
        // 5-20 s for that to time out - the dashboard sat on a spinner.
        target: 'http://127.0.0.1:12042',
        changeOrigin: true,
      },
    },
  },
})

import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

export default defineConfig(({ mode }) => {
  const isE2E = mode === 'e2e'

  return {
    plugins: [react()],
    server: {
      host: '127.0.0.1',
      port: isE2E ? 5174 : 5173,
      strictPort: true,
      proxy: {
        '/api': {
          target: isE2E
            ? 'http://127.0.0.1:8002'
            : 'http://127.0.0.1:8001',
        },
      },
    },
  }
})
import react from '@vitejs/plugin-react'
import { defineConfig, loadEnv } from 'vite'

// https://vite.dev/config/
export default defineConfig(({ mode }) => {
  // A git-ignored frontend/.env.local can point a working copy elsewhere,
  // e.g. a second instance: ORBIT_DEV_PORT=5174, VITE_API_PROXY_TARGET=http://127.0.0.1:8198.
  const env = { ...loadEnv(mode, process.cwd(), ''), ...process.env }
  return {
    plugins: [react()],
    server: {
      host: true,
      port: Number(env.ORBIT_DEV_PORT) || 5173,
      strictPort: Boolean(env.ORBIT_DEV_PORT),
      proxy: {
        // In dev, talk to the backend directly; in the Docker image the
        // same /api prefix is proxied by nginx instead (see nginx.conf).
        '/api': {
          target: env.VITE_API_PROXY_TARGET || 'http://127.0.0.1:8095',
          changeOrigin: true,
        },
      },
    },
  }
})

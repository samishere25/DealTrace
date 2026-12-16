import { networkInterfaces } from 'node:os'
import { fileURLToPath, URL } from 'node:url'
import tailwindcss from '@tailwindcss/vite'
import react from '@vitejs/plugin-react'
import { defineConfig } from 'vitest/config'

// The DealTrace API. In development Vite proxies /api to it, so the refresh cookie stays same-origin.
const API_TARGET = process.env.DEALTRACE_API_URL ?? 'http://localhost:8000'

// With --host (dev.ps1 web-lan) a phone on the same Wi-Fi can open the web app. The customer QR code then uses this
// computer's current Wi-Fi address, so it keeps working when the router hands out a new one.
function lanIp(): string {
  if (!process.argv.includes('--host')) return ''
  const ips = Object.values(networkInterfaces())
    .flatMap((list) => list ?? [])
    .filter((a) => a.family === 'IPv4' && !a.internal)
    .map((a) => a.address)
  return ips.find((ip) => ip.startsWith('192.168.')) ?? ips.find((ip) => ip.startsWith('10.')) ?? ''
}

// https://vite.dev/config/
export default defineConfig({
  plugins: [react(), tailwindcss()],
  define: {
    'import.meta.env.VITE_LAN_IP': JSON.stringify(lanIp()),
  },
  resolve: {
    alias: {
      '@': fileURLToPath(new URL('./src', import.meta.url)),
    },
  },
  server: {
    proxy: {
      '/api': { target: API_TARGET, changeOrigin: false },
    },
  },
  preview: {
    proxy: {
      '/api': { target: API_TARGET, changeOrigin: false },
    },
  },
  test: {
    include: ['src/**/*.test.ts', 'src/**/*.test.tsx'],
    passWithNoTests: true,
  },
})

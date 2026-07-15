import path from 'node:path'
import { defineConfig } from 'vitest/config'
import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'

// https://vite.dev/config/
export default defineConfig(({ mode }) => ({
  plugins: [react(), tailwindcss()],
  define:
    mode === 'test'
      ? { 'import.meta.env.VITE_API_BASE_URL': JSON.stringify('') }
      : undefined,
  resolve: {
    alias: {
      '@': path.resolve(__dirname, './src'),
    },
  },
  build: {
    rolldownOptions: {
      output: {
        codeSplitting: {
          includeDependenciesRecursively: false,
          maxSize: 400_000,
          groups: [
            {
              name: 'welcome-three',
              test: /node_modules[\\/]three[\\/]/,
              priority: 30,
              maxSize: 400_000,
            },
            {
              name: 'welcome-r3f',
              test: /node_modules[\\/]@react-three[\\/]/,
              priority: 20,
              maxSize: 400_000,
            },
          ],
        },
      },
    },
  },
  test: {
    include: ['src/**/*.test.{ts,tsx}'],
    environment: 'jsdom',
    setupFiles: ['./src/test/setup.ts'],
    css: true,
  },
}))

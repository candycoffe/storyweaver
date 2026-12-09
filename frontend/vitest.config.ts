import { fileURLToPath, URL } from 'node:url'

import { defineConfig } from 'vitest/config'

// 纯逻辑单测：不需要 DOM，环境保持 node，测试跑得比 jsdom 快一个量级。
export default defineConfig({
  resolve: {
    alias: {
      '@': fileURLToPath(new URL('./src', import.meta.url)),
    },
  },
  test: {
    environment: 'node',
    include: ['src/**/*.test.ts'],
  },
})

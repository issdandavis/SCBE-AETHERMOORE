const { defineConfig } = require('vitest/config') as typeof import('vitest/config');

module.exports = defineConfig({
  resolve: {
    extensions: ['.ts', '.mjs', '.js', '.json'],
  },
  test: {
    globals: true,
    environment: 'node',
    include: ['tests/**/*.perf.test.ts'],
    exclude: ['**/node_modules/**', '**/dist/**'],
    fileParallelism: false,
    maxWorkers: 1,
    minWorkers: 1,
    testTimeout: 120_000,
  },
});

const { defineConfig } = require('vitest/config') as typeof import('vitest/config');

module.exports = defineConfig({
  resolve: {
    // Map .js imports to .ts source files for proper test resolution
    extensions: ['.ts', '.mjs', '.js', '.json'],
    alias: {
      // Resolve src/*.js imports to src/*.ts for testing
    },
  },
  plugins: [
    {
      name: 'strip-shebang',
      transform(code: string, id: string) {
        if (id.endsWith('.mjs') && code.startsWith('#!')) {
          return { code: code.replace(/^#![^\n]*\n/, '\n'), map: null };
        }
      },
    },
  ],
  test: {
    globals: true,
    environment: 'node',
    include: ['tests/**/*.test.ts'],
    exclude: [
      '**/node_modules/**',
      '**/dist/**',
      '**/scbe-aethermoore/**',
      '**/scbe-aethermoore-demo/**',
      '**/e2e/**',
      '**/*.perf.test.ts',
    ],
    testTimeout: 30000,
    // Enterprise test suite configuration
    coverage: {
      provider: 'v8',
      reporter: ['text', 'text-summary', 'json', 'html', 'lcov'],
      reportsDirectory: './coverage',
      exclude: [
        '**/node_modules/**',
        '**/dist/**',
        '**/tests/**',
        '**/*.test.ts',
        '**/*.config.ts',
        '**/demo-runner.ts',
      ],
      all: true,
      // Coverage thresholds - fail if below these values
      thresholds: {
        lines: 80,
        functions: 80,
        branches: 70,
        statements: 80,
      },
    },
    // Property-based testing configuration
    // Each property test should run minimum 100 iterations
    // Use fast-check with { numRuns: 100 } or higher
  },
});

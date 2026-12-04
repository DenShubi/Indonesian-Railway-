import { defineConfig } from 'vitest/config';

// Kept apart from vite.config.ts: the tests need none of the app's base-path or
// MapLibre worker settings, and they run in Node, not a browser.
export default defineConfig({
  test: {
    include: ['src/**/__tests__/*.test.ts'],
    environment: 'node',
  },
});

import react from '@vitejs/plugin-react';
import { defineConfig } from 'vitest/config';

// The SPA calls the API same-origin via /api (proxied in dev), so no CORS is needed and the
// SameSite=Strict session cookie works.
export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    strictPort: true,
    proxy: {
      '/api': { target: 'http://127.0.0.1:8000', changeOrigin: false },
    },
  },
  // Pre-bundle at startup so the first page load is not interrupted by a dependency re-optimisation
  // reload (seen as a cold-start timeout in the Playwright suite).
  optimizeDeps: {
    include: [
      '@radix-ui/react-dialog',
      '@radix-ui/react-dropdown-menu',
      '@radix-ui/react-popover',
      '@radix-ui/react-tabs',
      '@tanstack/react-query',
      'react-router-dom',
      'react-hook-form',
      '@hookform/resolvers/zod',
      'zod',
      'lucide-react',
    ],
  },
  build: { sourcemap: false },
  test: {
    environment: 'jsdom',
    globals: true,
    setupFiles: ['./src/test/setup.ts'],
    css: false,
  },
});

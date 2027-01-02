import { defineConfig } from 'vitest/config'
import react from '@vitejs/plugin-react'

// https://vite.dev/config/
export default defineConfig({
  // Relative base so the built template works under any GitHub Pages subpath.
  base: './',
  plugins: [react()],
  build: {
    // Split third-party libraries into their own stable chunk. Vendor code
    // changes far less often than app code, so a content-hashed vendor bundle
    // stays cached in browsers/CDN across deploys — repeat visitors only
    // re-download the (small) app chunks that actually changed.
    //
    // After the vendor split below, the only chunk above the default 500 KB
    // warning is `editor-vendor` (~520 KB: TipTap + ProseMirror). It is a lazy,
    // route-scoped chunk and cannot be split further (rolldown re-merges its
    // singly-imported halves), so lift the warning threshold just past it to
    // keep the build output clean. This is a reporting threshold only — it does
    // not change what is emitted.
    chunkSizeWarningLimit: 600,
    rollupOptions: {
      output: {
        // Split third-party code by concern so a single ~990 KB `vendor` blob
        // doesn't block first paint. Each group is content-hashed independently,
        // and the heavy ones (editor stack, auth widget) ride only the lazy
        // routes that import them — the landing/login paths never download them.
        advancedChunks: {
          groups: [
            // `use-sync-external-store` is React's external-store shim: zustand
            // (every app store) and Clerk both pull it, so it must sit with React.
            // Left unclaimed, the editor group took it, and then every eager chunk
            // that needed it imported `editor-vendor` -- which is how 520 KB of
            // TipTap ended up on the critical path of every page.
            { name: 'react-vendor', priority: 100,
              test: /[\\/]node_modules[\\/](react|react-dom|react-router|react-router-dom|scheduler|use-sync-external-store)[\\/]/ },
            // Same story, smaller: react-joyride's deep-equal helper.
            { name: 'shared-vendor', priority: 95,
              test: /[\\/]node_modules[\\/]fast-equals[\\/]/ },
            { name: 'realtime-vendor', priority: 90,
              test: /[\\/]node_modules[\\/](yjs|y-protocols|y-webrtc|y-indexeddb|lib0|simple-peer)[\\/]/ },
            { name: 'editor-vendor', priority: 80,
              test: /[\\/]node_modules[\\/](@tiptap|prosemirror-[^\\/]+)[\\/]/ },
            { name: 'clerk-vendor', priority: 70, test: /[\\/]node_modules[\\/]@clerk[\\/]/ },
            { name: 'motion-vendor', priority: 60, test: /[\\/]node_modules[\\/](motion|framer-motion)[\\/]/ },
            { name: 'markdown-vendor', priority: 50, test: /[\\/]node_modules[\\/](marked|dompurify)[\\/]/ },
            { name: 'ui-vendor', priority: 40, test: /[\\/]node_modules[\\/](lucide-react|react-joyride)[\\/]/ },
            { name: 'vendor', priority: 1, test: /[\\/]node_modules[\\/]/ },
          ],
        },
      },
    },
  },
  define: {
    'import.meta.env.VITE_BUILD_ID': JSON.stringify(process.env.VITE_BUILD_ID || `v9-${Date.now()}`),
  },
  server: {
    watch: { usePolling: true, interval: 300 },
    proxy: {
      // Same-origin cookie proxying: the browser only ever talks to
      // :5173, so the JWT/CSRF cookies (SameSite=Strict) are always
      // first-party from its perspective — Vite forwards to Flask
      // server-side, which is not a "site" the SameSite policy sees.
      '/api': {
        target: process.env.VITE_API_TARGET || 'http://localhost:5000',
        changeOrigin: true,
      },
    },
  },
  test: {
    environment: 'jsdom',
    globals: true,
    setupFiles: ['./src/test/setup.js'],
  },
})

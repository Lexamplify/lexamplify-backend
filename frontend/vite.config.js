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
        manualChunks(id) {
          if (!id.includes('node_modules')) return undefined;
          // React core — changes rarely, so it keeps a long-lived cached chunk.
          if (/[\\/]node_modules[\\/](react|react-dom|react-router|react-router-dom|scheduler)[\\/]/.test(id)) {
            return 'react-vendor';
          }
          // Realtime collaboration stack (Yjs CRDT + WebRTC/IndexedDB providers).
          // Only the collaborative-draft route needs it; keeping it apart from the
          // editor core keeps each chunk comfortably under the size-warning limit.
          if (/[\\/]node_modules[\\/](yjs|y-protocols|y-webrtc|y-indexeddb|lib0|simple-peer)[\\/]/.test(id)) {
            return 'realtime-vendor';
          }
          // Rich-text editor core (TipTap wrapper + ProseMirror engine). Large,
          // and only needed on the draft-editor / collaborative-draft routes, so
          // it never loads on the landing/login/admin paths. It stays a single
          // chunk because rolldown merges a singly-imported sub-chunk (e.g. a
          // separate ProseMirror chunk, which only TipTap imports) back into its
          // sole importer — see chunkSizeWarningLimit below.
          if (/[\\/]node_modules[\\/](@tiptap|prosemirror-[^\\/]+)[\\/]/.test(id)) {
            return 'editor-vendor';
          }
          // Clerk auth widget — heavy, used only on the /clerk-login route.
          if (/[\\/]node_modules[\\/]@clerk[\\/]/.test(id)) {
            return 'clerk-vendor';
          }
          // Animation library (motion / framer-motion).
          if (/[\\/]node_modules[\\/](motion|framer-motion)[\\/]/.test(id)) {
            return 'motion-vendor';
          }
          // Markdown rendering + HTML sanitization.
          if (/[\\/]node_modules[\\/](marked|dompurify)[\\/]/.test(id)) {
            return 'markdown-vendor';
          }
          // Icon set + onboarding tour.
          if (/[\\/]node_modules[\\/](lucide-react|react-joyride)[\\/]/.test(id)) {
            return 'ui-vendor';
          }
          // Everything else third-party.
          return 'vendor';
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

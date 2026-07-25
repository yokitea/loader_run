import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import legacy from '@vitejs/plugin-legacy'

// Custom plugin to remove crossorigin and nomodule attributes.
// WKWebView on older macOS blocks crossorigin local requests.
const removeCrossOriginPlugin = () => ({
  name: 'remove-crossorigin',
  transformIndexHtml(html) {
    return html
      .replace(/ crossorigin(=["'][^"']*["'])?/g, '')
      .replace(/ nomodule/g, '')
  }
})

// https://vite.dev/config/
export default defineConfig({
  plugins: [
    react(),
    legacy({
      targets: ['safari >= 12', 'defaults'],
      // Disable modern chunks entirely - only produce the legacy ES5 bundle.
      // This avoids the modern/legacy detection logic that confuses WKWebView on Mojave.
      renderModernChunks: false,
      additionalLegacyPolyfills: ['regenerator-runtime/runtime']
    }),
    removeCrossOriginPlugin()
  ],
  build: {
    target: ['es2015', 'safari12']
  }
})

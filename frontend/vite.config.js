import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import legacy from '@vitejs/plugin-legacy'

// Custom plugin to remove crossorigin attributes injected by Vite or legacy plugin.
// WKWebView on older macOS blocks crossorigin local requests.
const removeCrossOriginPlugin = () => ({
  name: 'remove-crossorigin',
  transformIndexHtml(html) {
    return html.replace(/ crossorigin(=["'][^"']*["'])?/g, '')
  }
})

// https://vite.dev/config/
export default defineConfig({
  plugins: [
    react(),
    legacy({
      targets: ['defaults', 'safari >= 12'],
      additionalLegacyPolyfills: ['regenerator-runtime/runtime']
    }),
    removeCrossOriginPlugin()
  ],
  build: {
    target: ['es2015', 'safari12']
  }
})

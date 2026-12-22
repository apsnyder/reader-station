import { createHash } from 'node:crypto'
import { readdirSync, readFileSync } from 'node:fs'
import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import type { Plugin } from 'postcss'

const api = process.env.READER_DEV_API ?? 'http://127.0.0.1:8080'

const scopePdfStyles: Plugin = {
  postcssPlugin: 'reader-scope-pdf-styles',
  Once(root) {
    if (!root.source?.input.file?.endsWith('/pdfjs-dist/legacy/web/pdf_viewer.css')) return
    const scope = ':where(.pdf-stage)'
    root.walkRules(rule => {
      // Nested rules inherit their parent's scope. Keyframes use offsets rather than selectors.
      for (let parent = rule.parent; parent && parent.type !== 'root'; parent = parent.parent) {
        if (parent.type === 'rule' || (parent.type === 'atrule' && parent.name.endsWith('keyframes'))) return
      }
      rule.selectors = rule.selectors.map(selector => selector.startsWith(':root')
        ? selector.replace(':root', scope)
        : `${scope} ${selector}`)
    })
  },
}

export default defineConfig({
  build: { license: { fileName: 'assets/third-party-licenses.md' } },
  css: { postcss: { plugins: [scopePdfStyles] } },
  plugins: [react(), {
    name: 'reader-offline-shell',
    apply: 'build',
    generateBundle(_options, bundle) {
      for (const directory of ['cmaps', 'standard_fonts', 'wasm', 'iccs', 'web/images']) {
        const folder = new URL(`node_modules/pdfjs-dist/${directory}/`, import.meta.url)
        for (const file of readdirSync(folder, { withFileTypes: true }).filter(entry => entry.isFile())) {
          this.emitFile({ type: 'asset', fileName: `assets/pdf/${directory}/${file.name}`,
            source: readFileSync(new URL(file.name, folder)) })
        }
      }
      const assets = ['/', ...Object.keys(bundle).filter(file => file.startsWith('assets/')).map(file => `/${file}`)]
      const digest = createHash('sha256').update(JSON.stringify(assets)).digest('hex').slice(0, 16)
      const source = readFileSync(new URL('offline-worker.js', import.meta.url), 'utf8')
        .replace('__READER_SHELL__', JSON.stringify(`reader-shell-${digest}`))
        .replace('__READER_ASSETS__', JSON.stringify(assets))
      this.emitFile({ type: 'asset', fileName: 'reader-offline.js', source })
    },
  }],
  server: { proxy: { '/api': api, '/auth': api, '/safari-extension.zip': api } },
})

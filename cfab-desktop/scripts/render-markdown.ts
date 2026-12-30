/**
 * Writes a Markdown file as HTML the way the app and the usual code hosts show it, for a look at it in a browser.
 *
 * Usage: npx tsx scripts/render-markdown.ts <file.md> <file.html>
 */

import { readFileSync, writeFileSync } from 'node:fs'
import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import ReactMarkdown from 'react-markdown'
import remarkGfm from 'remark-gfm'

const [source, target] = process.argv.slice(2)
if (!source || !target) {
  console.error('Usage: npx tsx scripts/render-markdown.ts <file.md> <file.html>')
  process.exit(2)
}

const body = renderToStaticMarkup(createElement(ReactMarkdown, { remarkPlugins: [remarkGfm], skipHtml: true }, readFileSync(source, 'utf8')))
writeFileSync(target, `<!doctype html>\n<html lang="en"><head><meta charset="utf-8"><title>Markdown</title></head><body>\n${body}\n</body></html>\n`)

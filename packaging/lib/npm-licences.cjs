// Writes the licence texts of every npm package the app is built from, read from its lock file and node_modules.
// Usage: node npm-licences.cjs APP_DIR OUT_FILE
const { existsSync, readFileSync, readdirSync, writeFileSync } = require('node:fs')
const { join } = require('node:path')

const NOTICE_NAME = /^(licen[cs]e|copying|notice|thirdpartynotices)/i
const RULE = '='.repeat(80)

const MIT_TEXT = `Permission is hereby granted, free of charge, to any person obtaining a copy of this software and associated
documentation files (the "Software"), to deal in the Software without restriction, including without limitation the
rights to use, copy, modify, merge, publish, distribute, sublicense, and/or sell copies of the Software, and to permit
persons to whom the Software is furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all copies or substantial portions of the
Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO THE
WARRANTIES OF MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE AUTHORS OR
COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR
OTHERWISE, ARISING FROM, OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE SOFTWARE.`

// Node looks for a package beside its parent first, then in each folder above it.
function locate(packages, parent, name) {
  for (let base = parent; ; ) {
    const key = `${base ? `${base}/` : ''}node_modules/${name}`
    if (packages[key]) return key
    if (!base) return null
    const cut = base.lastIndexOf('/node_modules/')
    base = cut < 0 ? '' : base.slice(0, cut)
  }
}

function shippedPackages(lock) {
  const packages = lock.packages
  const found = new Set()
  const queue = Object.keys(packages[''].dependencies ?? {}).map((name) => ['', name])
  while (queue.length > 0) {
    const [parent, name] = queue.pop()
    const key = locate(packages, parent, name)
    if (!key || found.has(key)) continue
    found.add(key)
    const { dependencies, optionalDependencies } = packages[key]
    for (const next of Object.keys({ ...dependencies, ...optionalDependencies })) queue.push([key, next])
  }
  return [...found].sort()
}

function authorOf(manifest) {
  const { author } = manifest
  return (typeof author === 'string' ? author : author?.name) || `the authors of ${manifest.name}`
}

// A package with neither a text nor a licence we can write out stops the build.
function section(appDir, key, optional) {
  const dir = join(appDir, key)
  if (optional && !existsSync(dir)) return null
  const manifest = JSON.parse(readFileSync(join(dir, 'package.json'), 'utf8'))
  const texts = readdirSync(dir, { withFileTypes: true })
    .filter((entry) => entry.isFile() && NOTICE_NAME.test(entry.name))
    .map((entry) => readFileSync(join(dir, entry.name), 'utf8').trim())
  if (texts.length === 0 && manifest.license === 'MIT') texts.push(`Copyright (c) ${authorOf(manifest)}\n\n${MIT_TEXT}`)
  if (texts.length === 0) throw new Error(`${manifest.name} ${manifest.version} ships no licence text (${manifest.license})`)
  return [`${RULE}\n${manifest.name} ${manifest.version} (${manifest.license})\n${RULE}`, ...texts].join('\n\n')
}

function licenceDocument(appDir) {
  const lock = JSON.parse(readFileSync(join(appDir, 'package-lock.json'), 'utf8'))
  const sections = shippedPackages(lock).map((key) => section(appDir, key, lock.packages[key].optional)).filter(Boolean)
  if (sections.length === 0) throw new Error(`no installed packages found under ${appDir}`)
  return { count: sections.length, text: `${['The desktop app contains the software below, under these licences.', ...sections].join('\n\n\n')}\n` }
}

module.exports = { licenceDocument, shippedPackages }

if (require.main === module) {
  try {
    const { count, text } = licenceDocument(process.argv[2])
    writeFileSync(process.argv[3], text)
    console.log(`licence texts: ${count} npm packages`)
  } catch (error) {
    console.error(`error: ${error.message}`)
    process.exit(1)
  }
}

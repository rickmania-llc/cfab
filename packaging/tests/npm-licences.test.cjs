const assert = require('node:assert/strict')
const { mkdirSync, mkdtempSync, rmSync, writeFileSync } = require('node:fs')
const { tmpdir } = require('node:os')
const { dirname, join } = require('node:path')
const { afterEach, beforeEach, test } = require('node:test')
const { licenceDocument, shippedPackages } = require('../lib/npm-licences.cjs')

let app
beforeEach(() => { app = mkdtempSync(join(tmpdir(), 'npm-licences-')) })
afterEach(() => rmSync(app, { recursive: true, force: true }))

function write(path, text) {
  mkdirSync(dirname(join(app, path)), { recursive: true })
  writeFileSync(join(app, path), text)
}
function lock(dependencies, packages) {
  write('package-lock.json', JSON.stringify({ packages: { '': { dependencies, devDependencies: { tool: '1' } }, ...packages } }))
}
function install(key, manifest, files = {}) {
  write(`${key}/package.json`, JSON.stringify({ name: key.split('node_modules/').pop(), version: '1.0.0', license: 'MIT', ...manifest }))
  for (const [name, text] of Object.entries(files)) write(`${key}/${name}`, text)
}

test('follows dependencies of dependencies, the nested copy first, and leaves build tools out', () => {
  const packages = {
    'node_modules/a': { dependencies: { b: '2' } },
    'node_modules/a/node_modules/b': {},
    'node_modules/b': {},
    'node_modules/tool': { dev: true }
  }
  assert.deepEqual(shippedPackages({ packages: { '': { dependencies: { a: '1' } }, ...packages } }), [
    'node_modules/a',
    'node_modules/a/node_modules/b'
  ])
})

test('includes the licence and the third-party notices of a package', () => {
  lock({ a: '1' }, { 'node_modules/a': {} })
  install('node_modules/a', {}, { LICENSE: 'text of a', 'ThirdPartyNotices.txt': 'notices of a', 'README.md': 'not this' })
  const { count, text } = licenceDocument(app)
  assert.equal(count, 1)
  assert.match(text, /a 1\.0\.0 \(MIT\)/)
  assert.match(text, /text of a/)
  assert.match(text, /notices of a/)
  assert.doesNotMatch(text, /not this/)
})

test('writes the MIT text with the author when an MIT package ships none', () => {
  lock({ a: '1' }, { 'node_modules/a': {} })
  install('node_modules/a', { author: { name: 'A. Writer' } })
  assert.match(licenceDocument(app).text, /Copyright \(c\) A\. Writer\n\nPermission is hereby granted/)
})

test('fails for a package with no text and another licence', () => {
  lock({ a: '1' }, { 'node_modules/a': {} })
  install('node_modules/a', { license: 'BSD-3-Clause' })
  assert.throws(() => licenceDocument(app), /a 1\.0\.0 ships no licence text \(BSD-3-Clause\)/)
})

test('skips an optional package of another platform, but not a missing required one', () => {
  lock({ a: '1' }, { 'node_modules/a': { optionalDependencies: { mac: '1' } }, 'node_modules/mac': { optional: true } })
  install('node_modules/a', {}, { LICENSE: 'text of a' })
  assert.equal(licenceDocument(app).count, 1)
  lock({ a: '1', gone: '1' }, { 'node_modules/a': {}, 'node_modules/gone': {} })
  assert.throws(() => licenceDocument(app), /gone/)
})

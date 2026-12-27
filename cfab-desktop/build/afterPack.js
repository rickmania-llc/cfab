// Packaging can drop the executable bit on node-pty's native files, which breaks PTY spawn, so this sets it again.
// electron-builder `require`s this file, so it is plain JavaScript.

const { chmod } = require('node:fs/promises')
const { join } = require('node:path')

const NODE_PTY_UNIX_ARTIFACTS = ['pty.node', 'spawn-helper']

/**
 * @param {import('electron-builder').AfterPackContext} context
 */
module.exports = async function afterPack(context) {
  if (context.electronPlatformName === 'win32') {
    return
  }

  const unpackedReleaseDir = join(
    context.appOutDir,
    context.electronPlatformName === 'darwin'
      ? `${context.packager.appInfo.productFilename}.app/Contents/Resources/app.asar.unpacked`
      : 'resources/app.asar.unpacked',
    'node_modules',
    'node-pty',
    'build',
    'Release'
  )

  await Promise.all(
    NODE_PTY_UNIX_ARTIFACTS.map(async (name) => {
      const artifactPath = join(unpackedReleaseDir, name)
      try {
        await chmod(artifactPath, 0o755)
      } catch (err) {
        if (err.code !== 'ENOENT') throw err
        // `spawn-helper` is built only for macOS.
      }
    })
  )
}

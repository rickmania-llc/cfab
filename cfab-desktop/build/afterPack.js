// cfab-desktop/build/afterPack.js
//
// Fallback for node-pty's native artifacts (RD R6). `asarUnpack` in
// electron-builder.yml already unpacks node-pty by package, but asar
// extraction can drop the executable bit on Linux/macOS -- this hook
// re-applies `chmod 0o755` to `pty.node` and, critically, the
// extensionless `spawn-helper`, so PTY spawn (consumed later, D:6) is
// never silently broken by a packaging step outside this feature's
// control. Loaded by electron-builder via CommonJS `require`, not by the
// electron-vite/TypeScript build pipeline -- kept as plain JS.

const { chmod } = require('node:fs/promises')
const { join } = require('node:path')

const NODE_PTY_UNIX_ARTIFACTS = ['pty.node', 'spawn-helper']

/**
 * @param {import('electron-builder').AfterPackContext} context
 */
module.exports = async function afterPack(context) {
  if (context.electronPlatformName === 'win32') {
    // Windows' ConPTY artifacts (conpty.node, conpty_console_list.node,
    // OpenConsole.exe, conpty.dll) don't need the POSIX executable-bit
    // fix this hook applies -- nothing to do here.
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
        // Artifact absent for this build -- nothing to fix up.
      }
    })
  )
}

import { readFileSync } from 'node:fs'
import { homedir } from 'node:os'
import { join, resolve } from 'node:path'
import { defineConfig, externalizeDepsPlugin } from 'electron-vite'
import react from '@vitejs/plugin-react'
import type { Plugin } from 'vite'
import { resolveCfabDir } from './src/main/store/readScope'
import { STORE_PREFIX, readStoreImage } from './src/main/storeImage'

// Read per request from the dev app's own settings, so dev images follow the same cfab-dir override as main.
function devCfabDir(): string {
  const appData =
    process.platform === 'win32'
      ? (process.env.APPDATA ?? join(homedir(), 'AppData', 'Roaming'))
      : process.platform === 'darwin'
        ? join(homedir(), 'Library', 'Application Support')
        : (process.env.XDG_CONFIG_HOME ?? join(homedir(), '.config'))
  try {
    return resolveCfabDir(JSON.parse(readFileSync(join(appData, 'cfab-desktop', 'settings.json'), 'utf8')))
  } catch {
    return resolveCfabDir({ cfabDirOverride: null })
  }
}

// Under `electron-vite dev` the renderer loads from this server, not app://, so its evidence image requests land here.
function storeImagesInDev(): Plugin {
  return {
    name: 'cfab-store-images',
    apply: 'serve',
    configureServer(server) {
      server.middlewares.use((req, res, next) => {
        const pathname = new URL(req.url ?? '/', 'http://dev').pathname
        if (!pathname.startsWith(STORE_PREFIX)) return next()
        readStoreImage(pathname.slice(STORE_PREFIX.length), devCfabDir()).then((image) => {
          if (!image) {
            res.statusCode = 404
            res.end('Not Found')
            return
          }
          res.setHeader('Content-Type', image.contentType)
          res.setHeader('Cache-Control', 'no-store')
          res.end(image.bytes)
        }, next)
      })
    }
  }
}

// electron-vite's three build sections (RD R1). See also: R2 (single
// bundled preload), R6 (node-pty externalized from the main bundle so
// electron-builder can ship + rebuild the real package instead of a
// bundled copy), and D:9/D:13 (renderer `?worker` support for Monaco's
// `editor.worker` and xterm, pre-configured now so those later features
// drop in without touching this file).
export default defineConfig({
  main: {
    resolve: {
      alias: {
        '@shared': resolve('src/shared')
      }
    },
    build: {
      rollupOptions: {
        // node-pty ships a native addon; keep it a runtime `require()`
        // instead of bundling it, so electron-builder's asarUnpack (R6)
        // can unpack the real package. externalizeDepsPlugin (below)
        // does this for every `dependencies` entry automatically -- this
        // is explicit for the one package this feature's packaging is
        // built around.
        external: ['node-pty']
      }
    },
    plugins: [externalizeDepsPlugin()]
  },
  preload: {
    resolve: {
      alias: {
        '@shared': resolve('src/shared')
      }
    },
    build: {
      rollupOptions: {
        output: {
          // A sandboxed preload cannot `require` app CommonJS across
          // files (R2) -- bundle to exactly one file.
          format: 'cjs',
          entryFileNames: '[name].js'
        }
      }
    },
    plugins: [externalizeDepsPlugin()]
  },
  renderer: {
    resolve: {
      alias: {
        '@shared': resolve('src/shared'),
        '@renderer': resolve('src/renderer/src')
      }
    },
    worker: {
      // Pre-configured for `?worker` imports so D:9 (Monaco's bundled
      // `editor.worker`) and D:13 (xterm) drop in without touching this
      // file. Not consumed by this feature's empty shell.
      format: 'es'
    },
    build: {
      rollupOptions: {
        input: {
          index: resolve('src/renderer/index.html'),
          // D:15 (RD Technical Context "W2 renderer-entry reconciliation",
          // Decision 8, reconciliation (a) -- the recommended path): a
          // SECOND renderer HTML input for the Command Center (W2) tree, so
          // W1 (Workbench/Dockview) and W2 (plain React, no Dockview) build
          // as two clean, separate bundles rather than branching one shared
          // entry on window role. `WindowManager.ts` (D:2) loads
          // `app://bundle/command-center/index.html` for the `commandCenter`
          // window role -- see that file's `openOrFocus`.
          commandCenter: resolve('src/renderer/command-center/index.html'),
          // The pop-out terminal window: a THIRD renderer input, same shape
          // as the Command Center's. `WindowManager.openTerminalWindow` loads
          // `terminal-window/index.html?session=<id>`.
          terminalWindow: resolve('src/renderer/terminal-window/index.html')
        }
      }
    },
    plugins: [react(), storeImagesInDev()]
  }
})

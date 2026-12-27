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

export default defineConfig({
  main: {
    resolve: {
      alias: {
        '@shared': resolve('src/shared')
      }
    },
    build: {
      rollupOptions: {
        // node-pty has a native addon, so it stays a runtime `require()` that electron-builder can unpack and rebuild.
        // `externalizeDepsPlugin` already does this for every dependency; it is spelled out for this one.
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
          // A sandboxed preload cannot `require` other app files, so it is one CommonJS bundle.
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
      // Monaco's editor worker is imported with `?worker`.
      format: 'es'
    },
    build: {
      rollupOptions: {
        input: {
          index: resolve('src/renderer/index.html'),
          // One entry per kind of window, so each builds as its own bundle.
          commandCenter: resolve('src/renderer/command-center/index.html'),
          terminalWindow: resolve('src/renderer/terminal-window/index.html')
        }
      }
    },
    plugins: [react(), storeImagesInDev()]
  }
})

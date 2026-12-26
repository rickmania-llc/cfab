import type { CfabBridge } from '../shared/ipc'

// Global typing for the renderer: `window.cfab` is the one surface the
// preload (index.ts) exposes via `contextBridge.exposeInMainWorld`.
declare global {
  interface Window {
    cfab: CfabBridge
  }
}

export {}

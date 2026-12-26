import { net, protocol } from 'electron'
import { pathToFileURL } from 'node:url'
import { join } from 'node:path'
import { STORE_PREFIX, readStoreImage } from './storeImage'

/**
 * The exact shared renderer CSP (handoff §9 / RD R3). Identical in dev
 * and prod (Resolved Decision 1) -- never a dev-only relaxation, never
 * `blob:` in `worker-src`. `worker-src 'self'` is for Monaco's bundled
 * `editor.worker` (D:13); `style-src 'unsafe-inline'` is required only by
 * Monaco (#4927, no nonce in 0.55) and xterm's runtime style injection.
 */
export const CONTENT_SECURITY_POLICY =
  "default-src 'self'; script-src 'self'; worker-src 'self'; " +
  "style-src 'self' 'unsafe-inline'; img-src 'self' data:; " +
  "font-src 'self' data:; connect-src 'self'"

const SCHEME = 'app'
const BUNDLE_HOST = 'bundle'

export const APP_BUNDLE_URL = `${SCHEME}://${BUNDLE_HOST}/index.html`

async function serveStoreImage(encodedPath: string, getCfabDir: () => Promise<string>): Promise<Response> {
  const image = await getCfabDir().then((cfabDir) => readStoreImage(encodedPath, cfabDir), () => null)
  if (!image) return new Response('Not Found', { status: 404 })
  return new Response(image.bytes, {
    status: 200,
    headers: {
      'Content-Type': image.contentType,
      'Cache-Control': 'no-store',
      'Content-Security-Policy': CONTENT_SECURITY_POLICY
    }
  })
}

/**
 * Registers the `app` scheme as privileged. MUST be called before
 * `app.whenReady()` -- privileged-scheme registration is only honored
 * pre-ready. `standard`/`secure`/`supportFetchAPI`/`corsEnabled`/`stream`
 * let the renderer treat `app://` like a normal origin (relative fetches,
 * workers). Deliberately NOT `bypassCSP` -- D13 keeps CSP enforced on
 * this origin; this is origin plumbing, not a privilege grant.
 */
export function registerAppProtocolAsPrivileged(): void {
  protocol.registerSchemesAsPrivileged([
    {
      scheme: SCHEME,
      privileges: {
        standard: true,
        secure: true,
        supportFetchAPI: true,
        corsEnabled: true,
        stream: true
      }
    }
  ])
}

/**
 * Serves the renderer bundle on the `bundle` host in dev and prod alike (there is no Vite dev origin), plus
 * store evidence images under `/__store/`. Call it on `whenReady`, before any window loads, or the first
 * load has no handler.
 */
export function registerAppProtocolHandler(rendererDir: string, getCfabDir: () => Promise<string>): void {
  protocol.handle(SCHEME, async (request) => {
    const url = new URL(request.url)
    if (url.host !== BUNDLE_HOST) {
      return new Response('Not Found', { status: 404 })
    }
    if (url.pathname.startsWith(STORE_PREFIX)) {
      return serveStoreImage(url.pathname.slice(STORE_PREFIX.length), getCfabDir)
    }

    const relativePath = url.pathname === '' || url.pathname === '/' ? '/index.html' : url.pathname
    const fileUrl = pathToFileURL(join(rendererDir, relativePath))

    const response = await net.fetch(fileUrl.toString(), {
      bypassCustomProtocolHandlers: true
    })

    const headers = new Headers(response.headers)
    headers.set('Content-Security-Policy', CONTENT_SECURITY_POLICY)

    return new Response(response.body, {
      status: response.status,
      statusText: response.statusText,
      headers
    })
  })
}

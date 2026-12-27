import { net, protocol } from 'electron'
import { pathToFileURL } from 'node:url'
import { join } from 'node:path'
import { STORE_PREFIX, readStoreImage } from './storeImage'

/**
 * The HTML entry files repeat this in a meta tag; keep them identical. `style-src 'unsafe-inline'` is for the
 * styles Monaco and xterm inject at run time (Monaco 0.55 takes no nonce), `worker-src 'self'` for Monaco's worker;
 * `blob:` stays out of it.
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
 * Must run before `app.whenReady()`. The privileges make `app://` behave like a normal origin (relative fetches,
 * workers); `bypassCSP` is left off on purpose.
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
 * Serves the built renderer on the `bundle` host (in development the pages come from the Vite server), and store
 * evidence images under `/__store/`. Call it before any window loads, or the first load has no handler.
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

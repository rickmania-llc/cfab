// React StrictMode mounts dockview twice in development: the first api is disposed and `onReady` fires again with a
// new one. A plain "run once" guard would skip the live api, so this one keys on the resource's identity.
// Listeners outside the api's lifetime (on `window`, say) belong in a `useEffect` with cleanup instead.
import type { MutableRefObject } from 'react'

/** Runs `setup(resource)` once per distinct `resource`, tracked in `ref`. */
export function runOncePerInstance<T extends object>(
  ref: MutableRefObject<T | null>,
  resource: T,
  setup: (resource: T) => void
): void {
  if (ref.current === resource) return
  ref.current = resource
  setup(resource)
}

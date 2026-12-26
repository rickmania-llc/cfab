// The reusable React 19 StrictMode idempotency guard (RD d7-workbench-shell
// R9, grail Theme 5 + Recommendation 5 -- "the single most likely first-run
// bug"). Extracted out of `DockLayout.tsx`'s R1 commit into its own module
// so every later requirement that adds imperative shell wiring on top of
// the dockview API -- edge-group creation (R3), the maximize-center
// keybinding (R4), the `onDidMutateLayout`/`onDidLayoutFromJSON`
// persistence hooks (R5) -- extends this ONE guard rather than re-deriving
// it inline at each call site.
//
// -- Why identity, not call count --
// Verified against the installed `dockview-react@7.0.2` source
// (`node_modules/dockview-react/dist/esm/dockview/dockview.js`): its mount
// effect is `useEffect(() => { const api = createDockview(...);
// onReady({api}); return () => api.dispose() }, [])`. Under React 19
// StrictMode's dev-only double-invoke, `onReady` fires twice, but the FIRST
// `DockviewApi` is fully disposed before the SECOND, live instance is
// created and handed to the second call. (Upstream dockview issue #866 --
// "SplitviewReact rendered twice in a DOM under StrictMode" -- was fixed in
// dockview 4.0.0; this app is pinned to 7.0.2, well past that fix.)
//
// A guard that unconditionally skips every call after the first would
// therefore be WRONG here: it would ignore the second call's real, live
// `DockviewApi` and leave the workbench (or an edge group, or a keybinding)
// never initialized against it. `runOncePerInstance` guards on the
// RESOURCE'S OWN IDENTITY instead -- it only ever skips a genuine
// same-instance re-invoke (which this library does not currently produce,
// but costs nothing to guard against), and always runs `setup` again for a
// new/different resource.
//
// -- The other half: side effects outside the dockview API's disposable
// lifecycle --
// Anything that is NOT scoped to a `DockviewApi`/`DockviewGroupPanelApi`
// instance -- e.g. a `window`-level keydown listener for the
// maximize-center binding (R4) -- must NOT be registered from inside
// `onReady` with no matching teardown. Use a plain React `useEffect` with a
// cleanup function instead: StrictMode's mount/cleanup/remount cycle is
// already safe for that pattern by construction (React calls the cleanup
// between the two invokes), so no extra guard is needed there.
import type { MutableRefObject } from 'react'

/**
 * Runs `setup(resource)` at most once per distinct `resource` identity,
 * tracked in `ref`. Call this from an imperative entry point (like
 * dockview-react's `onReady`) that may legitimately fire more than once
 * with a different underlying resource each time.
 */
export function runOncePerInstance<T extends object>(
  ref: MutableRefObject<T | null>,
  resource: T,
  setup: (resource: T) => void
): void {
  if (ref.current === resource) return
  ref.current = resource
  setup(resource)
}

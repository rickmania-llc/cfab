// saveSuppression (RD d17-universe-tabs R2, hoisted into its own leaf at
// R6) -- the ONE window that keeps programmatic layout bursts out of the
// session auto-save.
//
// -- The invariant --
// **No save is ever composed mid-burst.** Two programmatic burst sources
// remain after the perspective system's removal: the startup `fromJSON`
// restore, and a universe switch's capture -> close -> recreate. Both fire
// storms of dockview layout events that describe a half-torn-down layout;
// persisting one would round-trip the user into a broken arrangement.
//
// dockview's `DockviewOrigin` defaults to `'user'` (verified against the
// installed `dockview-core@7.0.2` `.d.ts`: "the origin of the operation
// currently in progress (`'user'` by default)", and `withOrigin` is not on
// the public `DockviewApi`), so a burst's own `addPanel`/`removePanel`
// calls are indistinguishable from user gestures at the event level. The
// WINDOW, not an origin filter, is what makes them safe.
//
// -- Why its own module --
// The state has to be reachable from both sides of a would-be import
// cycle: `universeStore` opens the window (it owns the switch), and
// `layoutPersistence` consults it and provides the actual saver -- while
// `layoutPersistence` already imports `universeStore` to seed records on
// restore and capture them on save. This leaf imports nothing, so the
// graph stays acyclic. (Same cycle-breaking move as `centerDocument.ts`.)
export const ECHO_WINDOW_MS = 500

/** Nesting depth of in-flight programmatic bursts (>0 => one is running RIGHT NOW). */
let burstDepth = 0
/**
 * Nesting depth of in-flight STARTUP RESTORES (D:17 triage, QC W-3) --
 * open from the moment `DockLayout.handleReady` asks for the stored blob
 * until that async load has been applied (or has fallen back).
 *
 * The burst window above covers only the SYNCHRONOUS apply; the await in
 * between was unguarded, and a save could be composed inside it against a
 * completely unseeded `universeStore`. The trigger is essentially
 * deterministic rather than exotic: `wireLeftGroup()` subscribes
 * `group.onDidDimensionsChange(saveUnlessEcho)`, and `ShellManager`'s own
 * rAF-deferred `watchElementResize` always produces a first observation
 * differing from the initial `0,0`, which drives `Splitview.layout` ->
 * `BasePanelView.layout` -> an UNCONDITIONAL dimension fire. So ~one frame
 * after mount a save is armed at +350ms with no burst in flight and no
 * echo window open. If `layout.load` has not resolved by then -- plausible
 * on a cold start, where `app.whenReady` kicks off a recursive chokidar
 * watch and a manifest check concurrently with window creation --
 * `composeWorkbenchState` reads the unseeded stores and persists
 * `emptyUniverses()` + an empty dock over ALL FIVE universes.
 *
 * Nothing recovered it: the restore path passes `saveAfter:false`, there
 * is no quit-time flush, and on the next launch the compatibility check
 * passes for the empty state (`[].every()` is vacuously true) so it is
 * applied rather than rejected.
 *
 * A DEPTH, not a boolean, because React StrictMode runs two
 * `loadInitialLayout` chains in dev -- the first to settle must not clear
 * the guard out from under the second.
 */
let restoreDepth = 0
/** Wall-clock deadline until which layout-change events are treated as burst echo. */
let suppressChangesUntil = 0
/** The single post-switch save, re-armed by each burst so a rapid rail double-switch still saves exactly once. */
let postBurstSaveTimer: ReturnType<typeof setTimeout> | undefined
/** Published by the mounted `useLayoutAutoSave` -- `null` before the first mount and after unmount. */
let saveHandle: { saveNow: () => void } | null = null

/** True while a startup restore is still in flight -- see `restoreDepth`. */
export function isRestorePending(): boolean {
  return restoreDepth > 0
}

/**
 * Brackets the whole ASYNC startup restore (QC W-3). Call `beginRestore()`
 * before kicking the load off and `endRestore()` in a `finally`, so the
 * guard is released on the fallback path too.
 */
export function beginRestore(): void {
  restoreDepth++
}

export function endRestore(): void {
  if (restoreDepth > 0) restoreDepth--
}

/** True while a programmatic burst is running, within its trailing echo window, or while the startup restore has not yet resolved. */
export function isSavingSuppressed(): boolean {
  return isRestorePending() || burstDepth > 0 || Date.now() < suppressChangesUntil
}

/**
 * True whenever composing a save right now would capture incoherent state
 * -- DURING a burst (a half-torn-down layout) or before the startup
 * restore has seeded the stores (an empty one). This is the guard the
 * composition site itself checks, so it must cover both: unlike
 * `isSavingSuppressed`, a save can reach `saveNow` on a timer armed BEFORE
 * either condition opened, which is exactly how QC W-3's startup clobber
 * got through.
 *
 * (Named `isBurstInProgress` until D:17 triage widened it past bursts.)
 */
export function isSaveCompositionUnsafe(): boolean {
  return burstDepth > 0 || isRestorePending()
}

/** Opens the trailing echo window (also called directly by `onDidLayoutFromJSON`, whose burst dockview emits without going through `runSuppressed`). */
export function openEchoWindow(): void {
  suppressChangesUntil = Date.now() + ECHO_WINDOW_MS
}

/** Lets the mounted auto-save hook publish its immediate-save entry point; pass `null` on unmount. */
export function setSaveHandle(handle: { saveNow: () => void } | null): void {
  saveHandle = handle
}

/**
 * Cancels a pending post-burst save (D:17 triage, I-8).
 *
 * `useLayoutAutoSave`'s cleanup cleared its OWN debounce timer and dropped
 * the save handle, but this module-level timer kept running and then fired
 * into a null handle -- silently dropping a universe switch performed
 * within `ECHO_WINDOW_MS` of teardown, with no trace. Restores the symmetry
 * the rest of that cleanup already has.
 */
export function cancelPendingBurstSave(): void {
  clearTimeout(postBurstSaveTimer)
  postBurstSaveTimer = undefined
}

function runSuppressed(body: () => void, saveAfter: boolean): void {
  burstDepth++
  try {
    body()
  } finally {
    burstDepth--
    if (burstDepth === 0) {
      openEchoWindow()
      clearTimeout(postBurstSaveTimer)
      if (saveAfter) {
        postBurstSaveTimer = setTimeout(() => saveHandle?.saveNow(), ECHO_WINDOW_MS)
      }
    }
  }
}

/**
 * Runs a universe switch's whole capture -> close -> recreate burst with
 * persistence suppressed, then schedules **exactly one** save for after
 * the trailing echo settles -- capturing the coherent POST-switch state.
 */
export function runWithSwitchSuppressed(body: () => void): void {
  runSuppressed(body, true)
}

/**
 * Runs a startup/fallback restore with persistence suppressed and NO
 * trailing save: a restore has nothing new to persist -- it would just
 * write back what it read (and, on the fallback path, would overwrite the
 * user's blob with the shipped default before they have touched anything).
 */
export function runWithRestoreSuppressed(body: () => void): void {
  runSuppressed(body, false)
}

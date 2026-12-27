// Keeps the layout auto-save out of startup restores and universe switches, which fire dockview events for a
// half-built layout. Dockview reports them as origin 'user', so a time window keeps them out, not an origin filter.
// This module imports nothing, so both `universeStore` and `layoutPersistence` can use it without an import cycle.
export const ECHO_WINDOW_MS = 500

/** Above 0 while a programmatic burst runs. */
let burstDepth = 0
/**
 * Above 0 while the startup layout load is pending; a save then would persist the still empty stores over the
 * user's layout. A count, not a flag: StrictMode runs two loads, and the first to end must not lift the guard.
 */
let restoreDepth = 0
let suppressChangesUntil = 0
/** Re-armed by each burst, so a quick double switch saves once. */
let postBurstSaveTimer: ReturnType<typeof setTimeout> | undefined
/** Set by the mounted `useLayoutAutoSave`, null otherwise. */
let saveHandle: { saveNow: () => void } | null = null

export function isRestorePending(): boolean {
  return restoreDepth > 0
}

/** Call `endRestore` in a `finally`, so a failed load releases the guard too. */
export function beginRestore(): void {
  restoreDepth++
}

export function endRestore(): void {
  if (restoreDepth > 0) restoreDepth--
}

/** For event handlers: also true in the short window after a burst, while its late events arrive. */
export function isSavingSuppressed(): boolean {
  return isRestorePending() || burstDepth > 0 || Date.now() < suppressChangesUntil
}

/** For the save itself: a timer armed before a burst or restore began can fire during it. */
export function isSaveCompositionUnsafe(): boolean {
  return burstDepth > 0 || isRestorePending()
}

/** Also called from `onDidLayoutFromJSON`, to cover the events that trail a `fromJSON`. */
export function openEchoWindow(): void {
  suppressChangesUntil = Date.now() + ECHO_WINDOW_MS
}

export function setSaveHandle(handle: { saveNow: () => void } | null): void {
  saveHandle = handle
}

/** The timer lives at module level, so the hook's cleanup must cancel it too. */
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

/** Runs a universe switch without saving in between, then saves exactly once after its events settle. */
export function runWithSwitchSuppressed(body: () => void): void {
  runSuppressed(body, true)
}

/**
 * No save afterwards: it would only write back what was read, and after a fallback it would overwrite the
 * user's stored layout with the default before they touched anything.
 */
export function runWithRestoreSuppressed(body: () => void): void {
  runSuppressed(body, false)
}

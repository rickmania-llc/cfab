// Per-window appearance state. Preview is per window, so an unsaved Settings preview never leaves the workbench.
import { useSyncExternalStore } from 'react'
import {
  colorSchemeFor,
  DEFAULT_APPEARANCE,
  resolveAppearanceTokens,
  sameAppearance,
  type Appearance
} from '../../../shared/appearance'

type AppearanceListener = (appearance: Appearance) => void

let persisted: { revision: number; appearance: Appearance } = { revision: -1, appearance: DEFAULT_APPEARANCE }
let preview: Appearance | null = null
let applied: Appearance | null = null
let initialized = false
const listeners = new Set<AppearanceListener>()

// Inline custom properties on <html> beat every stylesheet rule, including the preload's startup CSS.
export function applyAppearance(appearance: Appearance): void {
  const root = document.documentElement
  for (const [name, value] of Object.entries(resolveAppearanceTokens(appearance))) root.style.setProperty(name, value)
  root.style.colorScheme = colorSchemeFor(appearance)
  root.dataset.theme = appearance.theme
}

function refresh(): void {
  const effective = getEffectiveAppearance()
  if (applied && sameAppearance(applied, effective)) return
  applied = effective
  applyAppearance(effective)
  for (const listener of listeners) listener(effective)
}

export function getEffectiveAppearance(): Appearance {
  return preview ?? persisted.appearance
}

// A revision older than the one already applied is a late reply and must not roll the window back.
export function setPersistedAppearance(revision: number, appearance: Appearance): void {
  if (revision < persisted.revision) return
  persisted = {
    revision,
    appearance: sameAppearance(appearance, persisted.appearance) ? persisted.appearance : appearance
  }
  refresh()
}

export function setPreviewAppearance(appearance: Appearance | null): void {
  preview = appearance
  refresh()
}

export function subscribeAppearance(listener: AppearanceListener): () => void {
  listeners.add(listener)
  return () => {
    listeners.delete(listener)
  }
}

export function useAppearance(): Appearance {
  return useSyncExternalStore(subscribeAppearance, getEffectiveAppearance)
}

// Runs once per window before React renders, so the first commit already sees the saved appearance.
export function initAppearanceRuntime(): void {
  if (initialized) return
  initialized = true
  const { revision, appearance } = window.cfab.appearance.initial
  setPersistedAppearance(revision, appearance)
  // Every save broadcasts the full settings; unrelated or stale ones fall out in setPersistedAppearance.
  window.cfab.events.on('settings:changed', (settings) =>
    setPersistedAppearance(settings.settingsRevision, settings.appearance)
  )
  void window.cfab.settings
    .get()
    .then((settings) => setPersistedAppearance(settings.settingsRevision, settings.appearance))
    .catch(() => {})
}

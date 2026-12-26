// The Settings dialog, opened from `ActivityRail`'s Settings rail icon. A modal overlay (mirrors `ConfirmDialog`'s
// `.cfab-dialog*` chrome classes) rather than a Dockview panel: Settings is a rail-triggered global action with no
// panel `params` identity to restore. The sections come from `settings/sectionRegistry.ts`; this shell owns the
// open/close, load and save lifecycle, including the Project roots load and the roots-first save.
import { useCallback, useEffect, useRef, useState, useSyncExternalStore, type KeyboardEvent as ReactKeyboardEvent } from 'react'
import { CircleAlert, X } from 'lucide-react'
import type { AgentCapabilityResponse, AgentClient } from '../../shared/ipc'
import { AGENT_CLIENTS } from '../../shared/agentLaunch'
import { sameAppearance } from '../../shared/appearance'
import { toast, toastCliError } from '../components/shared'
import { cx } from '../components/shared/classNames'
import {
  getEffectiveAppearance,
  setPersistedAppearance,
  setPreviewAppearance
} from '../components/shared/appearanceRuntime'
import { launchErrorText, withCapabilityTimeoutRetry } from '../terminal/agentLaunchForm'
import { useCliCapabilities } from '../hooks/useCliCapabilities'
import { useSystemInfo } from '../hooks/useSystemInfo'
import {
  isSectionDirty,
  sectionHasErrors,
  SETTINGS_SECTIONS,
  type SettingsSectionContext
} from './settings/sectionRegistry'
import {
  appearanceFormDirty,
  buildSettingsPatch,
  formAppearance,
  projectRootsDirty,
  settingsFieldId,
  toForm,
  toProjectRootsState,
  validateSettingsForm,
  type ProjectRootsState,
  type SettingsFormState
} from './settings/settingsForm'
import './settingsDialog.css'

export interface SettingsDialogProps {
  isOpen: boolean
  onClose: () => void
  /** Opens at this section instead of the last one shown; read when the dialog mounts. */
  initialSection?: string | null
}

const PANEL_ID = 'cfab-settings-panel'
const NARROW_QUERY = '(max-width: 700px)'

// Module-level because ActivityRail unmounts the dialog on every close; it lasts for the session only.
let lastSectionId = 'locations'

function rememberSection(id: string): void {
  lastSectionId = id
}

function toMessage(err: unknown): string {
  return err instanceof Error ? err.message : String(err)
}

function tabId(sectionId: string): string {
  return `cfab-settings-tab-${sectionId}`
}

function subscribeNarrow(onChange: () => void): () => void {
  const query = window.matchMedia(NARROW_QUERY)
  query.addEventListener('change', onChange)
  return () => query.removeEventListener('change', onChange)
}

function isNarrow(): boolean {
  return window.matchMedia(NARROW_QUERY).matches
}

function sectionIndex(id: string): number {
  return Math.max(0, SETTINGS_SECTIONS.findIndex((section) => section.id === id))
}

export function SettingsDialog({ isOpen, onClose, initialSection }: SettingsDialogProps) {
  const [form, setForm] = useState<SettingsFormState | null>(null)
  const [initialForm, setInitialForm] = useState<SettingsFormState | null>(null)
  const [isSaving, setIsSaving] = useState(false)
  const [capabilities, setCapabilities] = useState<Partial<Record<AgentClient, AgentCapabilityResponse>>>({})
  const [capabilityErrors, setCapabilityErrors] = useState<Partial<Record<AgentClient, string>>>({})
  const { capabilities: cliCapabilities } = useCliCapabilities()
  const rootsAvailable =
    (cliCapabilities?.['config show']?.available ?? false) &&
    (cliCapabilities?.['config project-roots set']?.available ?? false)
  const [projectRoots, setProjectRoots] = useState<ProjectRootsState | null>(null)
  const [activeSectionId, setActiveSectionId] = useState(() => initialSection ?? lastSectionId)
  const [focusIndex, setFocusIndex] = useState(() => sectionIndex(initialSection ?? lastSectionId))
  const system = useSystemInfo()
  const [focusRequest, setFocusRequest] = useState(0)
  const pendingFocusRef = useRef<keyof SettingsFormState | null>(null)
  const tabRefs = useRef<(HTMLButtonElement | null)[]>([])
  const narrow = useSyncExternalStore(subscribeNarrow, isNarrow)

  function loadCapability(client: AgentClient, refresh: boolean, isCurrent: () => boolean = () => true): void {
    void withCapabilityTimeoutRetry(() =>
      window.cfab.agentLaunch.capabilities({ scope: { kind: 'settingsDefault' }, client, refresh })
    )
      .then((capability) => {
        if (!isCurrent()) return
        setCapabilities((current) => ({ ...current, [client]: capability }))
        setCapabilityErrors((current) => ({ ...current, [client]: undefined }))
      })
      .catch((error: unknown) => {
        // Stored explicit values remain visible; CLI default stays available.
        if (isCurrent()) setCapabilityErrors((current) => ({ ...current, [client]: launchErrorText(error) }))
      })
  }

  function refreshCapability(client: AgentClient): void {
    setCapabilityErrors((current) => ({ ...current, [client]: undefined }))
    loadCapability(client, true)
  }

  // Re-fetches live settings every time the dialog opens -- never trusts a
  // stale in-memory copy across opens (a runtime `cfabDirOverride` change
  // from elsewhere, however unlikely today, must still round-trip).
  useEffect(() => {
    if (!isOpen) return
    let cancelled = false
    void window.cfab.settings.get().then((settings) => {
      if (!cancelled) {
        const next = toForm(settings)
        setCapabilities({})
        setCapabilityErrors({})
        setInitialForm(next)
        setForm(next)
      }
    })
    return () => {
      cancelled = true
    }
  }, [isOpen])

  useEffect(() => {
    if (!isOpen) return
    let cancelled = false
    for (const client of AGENT_CLIENTS) loadCapability(client, false, () => !cancelled)
    return () => { cancelled = true }
  }, [isOpen])

  // Re-read on every open: the roots live in the CLI's machine config, which other tools also edit.
  useEffect(() => {
    if (!isOpen || !rootsAvailable) return
    let cancelled = false
    void window.cfab.cli.configShow().then((result) => {
      if (!cancelled) setProjectRoots(toProjectRootsState(result))
    })
    return () => {
      cancelled = true
    }
  }, [isOpen, rootsAvailable])

  // An untouched appearance follows the persisted value, which another window may change while this is open;
  // an invalid in-progress value keeps the last valid preview.
  useEffect(() => {
    if (!form || !initialForm) return
    const next = formAppearance(form)
    if (!next) return
    if (!appearanceFormDirty(form, initialForm)) setPreviewAppearance(null)
    else if (!sameAppearance(next, getEffectiveAppearance())) setPreviewAppearance(next)
  }, [form, initialForm])

  // The dialog unmounts on every close, so cleanup is the one path every way of closing goes through.
  useEffect(() => () => setPreviewAppearance(null), [])

  const handleClose = useCallback((): void => {
    setPreviewAppearance(null)
    onClose()
  }, [onClose])

  // Escape closes -- mirrors ConfirmDialog's own guarded-while-pending
  // Escape handling.
  useEffect(() => {
    if (!isOpen) return
    function onKey(event: KeyboardEvent): void {
      if (event.key === 'Escape' && !isSaving) handleClose()
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [isOpen, isSaving, handleClose])

  // Runs after the target section has rendered, so its field exists to take focus.
  useEffect(() => {
    const field = pendingFocusRef.current
    if (!field) return
    pendingFocusRef.current = null
    document.getElementById(settingsFieldId(field))?.focus()
  }, [focusRequest])

  if (!isOpen || !form || !initialForm) return null

  const errors = validateSettingsForm(form)
  const hasErrors = Object.keys(errors).length > 0
  const activeSection = SETTINGS_SECTIONS[sectionIndex(activeSectionId)]

  function updateForm<K extends keyof SettingsFormState>(key: K, value: SettingsFormState[K]): void {
    setForm((prev) => (prev ? { ...prev, [key]: value } : prev))
  }

  function selectSection(id: string): void {
    rememberSection(id)
    setActiveSectionId(id)
    setFocusIndex(sectionIndex(id))
  }

  function goToSection(id: string, focusField?: keyof SettingsFormState): void {
    selectSection(id)
    if (!focusField) return
    pendingFocusRef.current = focusField
    setFocusRequest((request) => request + 1)
  }

  function handleNavKeyDown(event: ReactKeyboardEvent<HTMLDivElement>): void {
    const count = SETTINGS_SECTIONS.length
    const previousKey = narrow ? 'ArrowLeft' : 'ArrowUp'
    const nextKey = narrow ? 'ArrowRight' : 'ArrowDown'
    let next: number | null = null
    if (event.key === nextKey) next = (focusIndex + 1) % count
    else if (event.key === previousKey) next = (focusIndex - 1 + count) % count
    else if (event.key === 'Home') next = 0
    else if (event.key === 'End') next = count - 1
    if (next === null) return
    event.preventDefault()
    setFocusIndex(next)
    tabRefs.current[next]?.focus()
  }

  async function handleSave(): Promise<void> {
    if (!form || !initialForm || hasErrors) return
    const patch = buildSettingsPatch(form, initialForm)
    setIsSaving(true)
    try {
      if (projectRoots && projectRootsDirty(rootsAvailable, projectRoots)) {
        const result = await window.cfab.cli.configSetRoots(projectRoots.roots)
        if (!result.ok) {
          toastCliError(result)
          return
        }
        // Resolved project paths change with the roots, but no store file does -- re-read explicitly.
        await window.cfab.watch.refresh()
      }
      const saved = await window.cfab.settings.set(patch)
      // Persisted before the preview clears, so the window never flashes back to the old theme in between.
      setPersistedAppearance(saved.settingsRevision, saved.appearance)
      setPreviewAppearance(null)
      toast('Settings saved')
      onClose()
    } catch (err) {
      toastCliError({ message: toMessage(err) })
    } finally {
      setIsSaving(false)
    }
  }

  const ctx: SettingsSectionContext = {
    form,
    initialForm,
    errors,
    update: updateForm,
    goToSection,
    agentCapabilities: { capabilities, errors: capabilityErrors, refresh: refreshCapability },
    projectRoots: {
      available: rootsAvailable,
      state: projectRoots,
      setRoots: (roots) => setProjectRoots((prev) => (prev ? { ...prev, roots } : prev))
    },
    isSaving,
    system
  }

  return (
    <div className="cfab-dialog-overlay">
      <div className="cfab-dialog cfab-settings-dialog" role="dialog" aria-modal="true" aria-label="Settings">
        <div className="cfab-dialog__header">
          <div className="cfab-dialog__title-row">
            <h2 className="cfab-dialog__title">Settings</h2>
          </div>
          <button type="button" onClick={handleClose} disabled={isSaving} aria-label="Close" className="cfab-dialog__close">
            <X size={16} />
          </button>
        </div>

        <div className="cfab-settings-dialog__body">
          <div
            role="tablist"
            aria-label="Settings sections"
            aria-orientation={narrow ? 'horizontal' : 'vertical'}
            className="cfab-settings-dialog__nav"
            onKeyDown={handleNavKeyDown}
            onBlur={(event) => {
              // Tabbing back into the nav lands on the selected section, not the last one arrowed to.
              if (!event.currentTarget.contains(event.relatedTarget)) setFocusIndex(sectionIndex(activeSection.id))
            }}
          >
            {SETTINGS_SECTIONS.map((section, index) => {
              const Icon = section.icon
              const dirty = isSectionDirty(section, ctx)
              const invalid = sectionHasErrors(section, errors)
              const attention = section.needsAttention?.(ctx) ?? false
              const selected = section.id === activeSection.id
              return (
                <button
                  key={section.id}
                  ref={(element) => {
                    tabRefs.current[index] = element
                  }}
                  id={tabId(section.id)}
                  type="button"
                  role="tab"
                  aria-selected={selected}
                  aria-controls={PANEL_ID}
                  aria-label={`${section.label}${dirty ? ', unsaved changes' : ''}${invalid ? ', has errors' : ''}${attention ? ', needs attention' : ''}`}
                  tabIndex={index === focusIndex ? 0 : -1}
                  className={cx('cfab-settings-dialog__tab', selected && 'cfab-settings-dialog__tab--active')}
                  onClick={() => selectSection(section.id)}
                  onFocus={() => setFocusIndex(index)}
                >
                  {Icon && <Icon size={14} aria-hidden="true" />}
                  <span className="cfab-settings-dialog__tab-label">{section.label}</span>
                  {invalid && <CircleAlert size={12} aria-hidden="true" className="cfab-settings-dialog__tab-error" />}
                  {dirty && <span aria-hidden="true" className="cfab-settings-dialog__tab-dirty" />}
                  {attention && <span aria-hidden="true" className="cfab-settings-dialog__tab-attention" />}
                </button>
              )
            })}
          </div>
          <div
            role="tabpanel"
            id={PANEL_ID}
            aria-labelledby={tabId(activeSection.id)}
            className="cfab-settings-dialog__panel"
          >
            {activeSection.render(ctx)}
          </div>
        </div>

        <div className="cfab-dialog__actions cfab-settings-dialog__footer">
          <button type="button" onClick={handleClose} disabled={isSaving} className="cfab-dialog__btn cfab-dialog__btn--cancel">
            Cancel
          </button>
          <button
            type="button"
            onClick={() => void handleSave()}
            disabled={isSaving || hasErrors}
            className="cfab-dialog__btn cfab-dialog__btn--primary"
          >
            Save
          </button>
        </div>
      </div>
    </div>
  )
}

export default SettingsDialog

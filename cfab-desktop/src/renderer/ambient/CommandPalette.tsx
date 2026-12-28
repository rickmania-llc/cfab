// The `Ctrl+Shift+P` overlay. This file owns keyboard traversal and the chained pickers; each group fetches its own
// rows and reports them through `onRowsChange`, so there is one flat list to move through.
import { useCallback, useEffect, useMemo, useRef, useState, type KeyboardEvent as ReactKeyboardEvent, type ReactNode } from 'react'
import { Search } from 'lucide-react'
import { ConfirmDialog, toastCliError, toastCliSuccess } from '../components/shared'
import type { EntityRef } from '../../shared/entity'
import { openEntity } from '../workbench/openEntity'
import { useOpenBotStore } from '../bots/openBotStore'
import { usePaletteStore, type ChainedPicker } from './paletteStore'
import { findAction, type ActionDefinition, type ActionRunContext } from './actionRegistry'
import { EntitiesGroup } from './groups/EntitiesGroup'
import { ActionsGroup } from './groups/ActionsGroup'
import { SessionsGroup } from './groups/SessionsGroup'
import './ambient.css'
import { isAgentLaunchModalActive } from '../terminal/modalActive'
import { useResumeInTerminal } from '../factory/useResumeInTerminal'
import { toCliToast } from '../cliError'

/** Every source of rows is normalised into this, so traversal treats them alike. */
export interface PaletteRow {
  id: string
  icon?: ReactNode
  label: string
  breadcrumb?: string
  hint?: string
  disabled?: boolean
  destructive?: boolean
  rightSlot?: ReactNode
  onActivate: () => void
}

/**
 * A row is not a focus stop, which would make dozens of Tab stops: focus stays in the combobox input, which
 * points at the active row with `aria-activedescendant`.
 */
export function PaletteRowView({ row, active }: { row: PaletteRow; active: boolean }) {
  return (
    <div
      role="option"
      aria-selected={active}
      aria-disabled={row.disabled}
      id={`palette-row-${row.id}`}
      className={
        'cfab-palette-row' +
        (active ? ' cfab-palette-row--active' : '') +
        (row.disabled ? ' cfab-palette-row--disabled' : '') +
        (row.destructive ? ' cfab-palette-row--destructive' : '')
      }
      onMouseDown={(event) => {
        event.preventDefault()
        if (!row.disabled) row.onActivate()
      }}
    >
      {row.icon && <span className="cfab-palette-row__icon">{row.icon}</span>}
      <span className="cfab-palette-row__label">{row.label}</span>
      {row.breadcrumb && <span className="cfab-palette-row__breadcrumb">{row.breadcrumb}</span>}
      {row.hint && <span className="cfab-palette-row__hint">{row.hint}</span>}
      {row.rightSlot}
    </div>
  )
}

function isPaletteShortcut(event: KeyboardEvent): boolean {
  return event.key.toLowerCase() === 'p' && event.shiftKey && (event.ctrlKey || event.metaKey)
}

function cleanActionLabel(label: string): string {
  return label.replace(/…$/, '').trim()
}

function firstEnabledId(rows: readonly PaletteRow[]): string | null {
  return rows.find((row) => !row.disabled)?.id ?? null
}

function closePalette(): void {
  usePaletteStore.getState().close()
}

function handleOpenEntity(ref: EntityRef, label: string): void {
  openEntity(ref)
  usePaletteStore.getState().addRecentEntity(ref, label)
  closePalette()
}

interface PendingConfirm {
  title: string
  message: ReactNode
  confirmLabel?: string
  run: () => Promise<void>
  actionId: string
  actionLabel: string
}

export function CommandPalette() {
  const isOpen = usePaletteStore((state) => state.isOpen)
  const query = usePaletteStore((state) => state.query)
  const activeRowId = usePaletteStore((state) => state.activeRowId)
  const pickerStack = usePaletteStore((state) => state.pickerStack)
  const recentItems = usePaletteStore((state) => state.recentItems)

  const [entitiesRows, setEntitiesRows] = useState<PaletteRow[]>([])
  const [actionsRows, setActionsRows] = useState<PaletteRow[]>([])
  const [sessionsRows, setSessionsRows] = useState<PaletteRow[]>([])
  const [pickerFilter, setPickerFilter] = useState('')
  const [promptValue, setPromptValue] = useState('')
  const [pendingConfirm, setPendingConfirm] = useState<PendingConfirm | null>(null)
  const [isConfirmPending, setIsConfirmPending] = useState(false)

  // A confirmation belongs to the palette session that asked for it: left pending, it would reappear on the next open.
  const [wasOpen, setWasOpen] = useState(isOpen)
  if (wasOpen !== isOpen) {
    setWasOpen(isOpen)
    if (!isOpen) setPendingConfirm(null)
  }

  const inputRef = useRef<HTMLInputElement>(null)
  const { requestResume, confirmDialog: resumeDialog } = useResumeInTerminal()

  useEffect(() => {
    function handleKeydown(event: KeyboardEvent): void {
      if (isAgentLaunchModalActive()) return
      if (!isPaletteShortcut(event)) return
      event.preventDefault()
      usePaletteStore.getState().toggle()
    }
    window.addEventListener('keydown', handleKeydown)
    return () => window.removeEventListener('keydown', handleKeydown)
  }, [])

  // Over an open bot the focus goes back to it, or what is typed next is lost. A page that was opened has its own.
  useEffect(() => {
    if (!isOpen) return
    const origin = document.activeElement
    inputRef.current?.focus()
    return () => {
      const isFree = document.activeElement === null || document.activeElement === document.body
      if (isFree && useOpenBotStore.getState().id !== null && origin instanceof HTMLElement) origin.focus()
    }
  }, [isOpen])

  const topPicker: ChainedPicker | undefined = pickerStack[pickerStack.length - 1]

  useEffect(() => {
    if (!isOpen) {
      // eslint-disable-next-line react-hooks/set-state-in-effect
      setPickerFilter('')
      setPromptValue('')
    }
  }, [isOpen])

  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect
    setPickerFilter('')
    setPromptValue('')
  }, [topPicker])

  // The groups build their rows from these handlers and report them back: a new one on every render would never settle.
  const runAction = useCallback((action: ActionDefinition): void => {
    const context: ActionRunContext = {
      pushListPicker: (opts) => usePaletteStore.getState().pushPicker({ kind: 'list', ...opts }),
      pushPrompt: (opts) => usePaletteStore.getState().pushPicker({ kind: 'prompt', ...opts }),
      clearPickers: () => usePaletteStore.getState().clearPickers(),
      runDirect: (run) => {
        void run()
          .then(() => {
            toastCliSuccess(`${cleanActionLabel(action.label)} — done`)
            usePaletteStore.getState().addRecentAction(action.id, action.label)
          })
          .catch((err: unknown) => toastCliError(toCliToast(err)))
          .finally(() => usePaletteStore.getState().close())
      },
      confirmAndRun: (opts) =>
        setPendingConfirm({ ...opts, actionId: action.id, actionLabel: action.label }),
      resumeInTerminal: (run) => {
        usePaletteStore.getState().addRecentAction(action.id, action.label)
        usePaletteStore.getState().close()
        requestResume(run)
      }
    }
    void Promise.resolve(action.run(context)).catch((err: unknown) => toastCliError(toCliToast(err)))
  }, [requestResume])

  function handleConfirm(): void {
    if (!pendingConfirm) return
    setIsConfirmPending(true)
    pendingConfirm
      .run()
      .then(() => {
        toastCliSuccess(`${cleanActionLabel(pendingConfirm.actionLabel)} — done`)
        usePaletteStore.getState().addRecentAction(pendingConfirm.actionId, pendingConfirm.actionLabel)
      })
      .catch((err: unknown) => toastCliError(toCliToast(err)))
      .finally(() => {
        setIsConfirmPending(false)
        setPendingConfirm(null)
        usePaletteStore.getState().close()
      })
  }

  const recentRows: PaletteRow[] = useMemo(
    () =>
      recentItems.map((item) => {
        if (item.kind === 'entity') {
          return {
            id: item.id,
            label: item.label,
            hint: 'recent',
            onActivate: () => handleOpenEntity(item.ref, item.label)
          }
        }
        const action = findAction(item.actionId)
        return {
          id: item.id,
          label: item.label,
          hint: 'recent action',
          disabled: !action,
          onActivate: () => action && runAction(action)
        }
      }),
    [recentItems, runAction]
  )

  const pickerRows: PaletteRow[] = useMemo(() => {
    if (topPicker?.kind !== 'list') return []
    const needle = pickerFilter.trim().toLowerCase()
    return topPicker.items
      .filter((item) => !needle || item.label.toLowerCase().includes(needle))
      .map((item) => ({
        id: `picker:${item.id}`,
        label: item.label,
        hint: item.hint,
        onActivate: () => topPicker.onSelect(item.id)
      }))
  }, [topPicker, pickerFilter])

  const groupRows = useMemo(
    () => [...entitiesRows, ...actionsRows, ...sessionsRows],
    [entitiesRows, actionsRows, sessionsRows]
  )

  const mode: 'picker-list' | 'picker-prompt' | 'recent' | 'groups' = topPicker
    ? topPicker.kind === 'list'
      ? 'picker-list'
      : 'picker-prompt'
    : query.trim() === ''
      ? 'recent'
      : 'groups'

  const currentRows: PaletteRow[] =
    mode === 'picker-list' ? pickerRows : mode === 'recent' ? recentRows : mode === 'groups' ? groupRows : []

  const rowIdsKey = currentRows.map((row) => row.id).join('|')

  useEffect(() => {
    const state = usePaletteStore.getState()
    if (!currentRows.some((row) => row.id === state.activeRowId)) {
      state.setActiveRowId(firstEnabledId(currentRows))
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [rowIdsKey])

  function moveActive(delta: number): void {
    const enabled = currentRows.filter((row) => !row.disabled)
    if (enabled.length === 0) return
    const currentPos = enabled.findIndex((row) => row.id === activeRowId)
    const basePos = currentPos === -1 ? 0 : currentPos
    const nextPos = (basePos + delta + enabled.length) % enabled.length
    usePaletteStore.getState().setActiveRowId(enabled[nextPos].id)
  }

  function activateCurrent(): void {
    if (mode === 'picker-prompt' && topPicker?.kind === 'prompt') {
      const value = promptValue.trim()
      if (value) topPicker.onSubmit(value)
      return
    }
    const row = currentRows.find((r) => r.id === activeRowId) ?? currentRows.find((r) => !r.disabled)
    row?.onActivate()
  }

  function handleKeyDown(event: ReactKeyboardEvent<HTMLDivElement>): void {
    if (event.key === 'ArrowDown') {
      event.preventDefault()
      moveActive(1)
    } else if (event.key === 'ArrowUp') {
      event.preventDefault()
      moveActive(-1)
    } else if (event.key === 'Enter') {
      event.preventDefault()
      activateCurrent()
    } else if (event.key === 'Escape') {
      event.preventDefault()
      if (pickerStack.length > 0) usePaletteStore.getState().popPicker()
      else usePaletteStore.getState().close()
    }
  }

  if (!isOpen) return resumeDialog

  const inputValue = mode === 'picker-list' ? pickerFilter : mode === 'picker-prompt' ? promptValue : query
  const inputPlaceholder =
    mode === 'picker-prompt' && topPicker?.kind === 'prompt'
      ? (topPicker.placeholder ?? 'Type a value…')
      : mode === 'picker-list' && topPicker?.kind === 'list'
        ? 'Filter…'
        : 'Search entities, actions, sessions…'
  const headerTitle = topPicker?.title

  function handleInputChange(value: string): void {
    if (mode === 'picker-prompt') setPromptValue(value)
    else if (mode === 'picker-list') setPickerFilter(value)
    else usePaletteStore.getState().setQuery(value)
  }

  return (
    <>
    <div
      className="cfab-palette-overlay"
      onMouseDown={(event) => {
        // The click would take the focus away again.
        event.preventDefault()
        closePalette()
      }}
    >
      <div
        className="cfab-palette"
        role="dialog"
        aria-modal="true"
        aria-label="Command palette"
        onMouseDown={(event) => event.stopPropagation()}
        onKeyDown={handleKeyDown}
      >
        <div className="cfab-palette__search">
          <Search size={14} aria-hidden="true" />
          <input
            ref={inputRef}
            type="text"
            value={inputValue}
            onChange={(event) => handleInputChange(event.target.value)}
            placeholder={inputPlaceholder}
            aria-label={headerTitle ?? 'Command palette search'}
            role="combobox"
            aria-expanded
            aria-controls="palette-listbox"
            aria-activedescendant={activeRowId ? `palette-row-${activeRowId}` : undefined}
            className="cfab-palette__input"
          />
        </div>

        {headerTitle && <div className="cfab-palette__picker-title">{headerTitle}</div>}

        <div id="palette-listbox" role="listbox" className="cfab-palette__body">
          {mode === 'picker-list' &&
            (pickerRows.length === 0 ? (
              <div className="cfab-palette-group__hint">No matches</div>
            ) : (
              pickerRows.map((row) => <PaletteRowView key={row.id} row={row} active={row.id === activeRowId} />)
            ))}

          {mode === 'picker-prompt' && (
            <div className="cfab-palette-group__hint">Press Enter to confirm, Esc to go back.</div>
          )}

          {mode === 'recent' &&
            (recentRows.length === 0 ? (
              <div className="cfab-palette-group__hint">
                No recent items yet — start typing to search entities, actions, and sessions.
              </div>
            ) : (
              recentRows.map((row) => <PaletteRowView key={row.id} row={row} active={row.id === activeRowId} />)
            ))}

          {mode === 'groups' && (
            <>
              <EntitiesGroup
                query={query}
                activeRowId={activeRowId}
                onRowsChange={setEntitiesRows}
                onOpenEntity={handleOpenEntity}
              />
              <ActionsGroup
                query={query}
                activeRowId={activeRowId}
                onRowsChange={setActionsRows}
                onRunAction={runAction}
              />
              <SessionsGroup
                query={query}
                activeRowId={activeRowId}
                onRowsChange={setSessionsRows}
                onClosePalette={closePalette}
              />
            </>
          )}
        </div>
      </div>
    </div>
    {/* Outside the overlay: a press inside the dialog would otherwise reach the overlay's close-on-mousedown. */}
    <ConfirmDialog
      isOpen={pendingConfirm !== null}
      isPending={isConfirmPending}
      title={pendingConfirm?.title ?? ''}
      message={pendingConfirm?.message ?? ''}
      confirmLabel={pendingConfirm?.confirmLabel ?? 'Confirm'}
      variant="destructive"
      onConfirm={handleConfirm}
      onClose={() => setPendingConfirm(null)}
    />
    {resumeDialog}
    </>
  )
}

export default CommandPalette

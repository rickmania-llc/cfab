// ContextMenu (RD d8-shared-primitives R6, catalog 3.8; NEW -- no direct
// port). A standard desktop right-click menu driven by an `items` prop.
// This feature ships the menu PRIMITIVE only -- the item sets (which
// actions, which guards) are each consumer's own (knowledge-navigator,
// planning-navigator, factory-navigator, ...).
//
// Viewport-edge clamping (R-I1, d16-desktop-punch-list): the root's
// `style={{left,top}}` below still seeds the RAW client coordinates on
// first render (needed so `getBoundingClientRect` below has real
// dimensions to measure); a `useLayoutEffect` then measures the mounted
// menu and clamps its `left`/`top` DIRECTLY on the DOM node (imperative,
// no React state) so the correction lands before the browser's next paint
// -- no visible flash at an off-screen position.
import { useEffect, useLayoutEffect, useRef, useState, type KeyboardEvent as ReactKeyboardEvent } from 'react'
import type { LucideIcon } from 'lucide-react'
import { cx } from './classNames'

/** Minimum gap (px) kept between the menu and every viewport edge (R-I1). */
const VIEWPORT_EDGE_MARGIN = 4

export interface ContextMenuItem {
  label: string
  icon?: LucideIcon
  action: () => void
  /** Destructive items are bottom-grouped + destructive-styled by this primitive (catalog 3.8) -- the consumer only flags them. */
  destructive?: boolean
  disabled?: boolean
  /** Shown as a native tooltip on a disabled item (e.g. "stop the running agents first"). */
  tooltip?: string
}

export interface ContextMenuProps {
  items: readonly ContextMenuItem[]
  /** Pointer position (client coordinates) to position the menu at. */
  x: number
  y: number
  onClose: () => void
}

export function ContextMenu({ items, x, y, onClose }: ContextMenuProps) {
  const menuRef = useRef<HTMLDivElement>(null)
  const [focusedIndex, setFocusedIndex] = useState(0)

  // Destructive items are ALWAYS bottom-grouped, regardless of the order the
  // consumer's `items` array lists them in (catalog 3.8 -- the primitive
  // enforces the grouping, not the consumer).
  const safeItems = items.filter((item) => !item.destructive)
  const destructiveItems = items.filter((item) => item.destructive)
  const ordered = [...safeItems, ...destructiveItems]
  const enabledIndexes = ordered
    .map((item, index) => (item.disabled ? -1 : index))
    .filter((index) => index >= 0)

  // Focus returns to the trigger (handoff §8) -- capture whatever had focus
  // when this menu opened (the right-clicked trigger, in the common case)
  // and restore it on close/unmount.
  useEffect(() => {
    const previouslyFocused = document.activeElement as HTMLElement | null
    return () => previouslyFocused?.focus?.()
  }, [])

  useEffect(() => {
    function handlePointerDown(event: MouseEvent): void {
      if (menuRef.current && !menuRef.current.contains(event.target as Node)) onClose()
    }
    function handleDocumentKeyDown(event: KeyboardEvent): void {
      if (event.key === 'Escape') {
        event.preventDefault()
        onClose()
      }
    }
    document.addEventListener('mousedown', handlePointerDown)
    document.addEventListener('keydown', handleDocumentKeyDown)
    return () => {
      document.removeEventListener('mousedown', handlePointerDown)
      document.removeEventListener('keydown', handleDocumentKeyDown)
    }
  }, [onClose])

  useEffect(() => {
    const firstEnabled = enabledIndexes[0]
    if (firstEnabled !== undefined) {
      // Mount-time focus seeding: functionally correct one-time initialization.
      // Suppressed per QC triage guidance rather than restructuring the hook.
      // eslint-disable-next-line react-hooks/set-state-in-effect
      setFocusedIndex(firstEnabled)
      menuRef.current?.querySelectorAll<HTMLButtonElement>('[role="menuitem"]')[firstEnabled]?.focus()
    }
    // Only on mount -- subsequent `items` identity changes shouldn't yank focus mid-navigation.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  // R-I1: clamp the mounted menu fully on-screen. Runs BEFORE the browser's
  // next paint (`useLayoutEffect`, not `useEffect`) so a menu opened near a
  // viewport edge never visibly flashes at the raw, unclamped `x`/`y`
  // first. Imperative DOM mutation (no React state) -- the root's inline
  // `style` below still seeds the initial `left`/`top` this effect corrects.
  useLayoutEffect(() => {
    const menu = menuRef.current
    if (!menu) return
    const rect = menu.getBoundingClientRect()
    const maxLeft = window.innerWidth - rect.width - VIEWPORT_EDGE_MARGIN
    const maxTop = window.innerHeight - rect.height - VIEWPORT_EDGE_MARGIN
    const clampedLeft = Math.max(VIEWPORT_EDGE_MARGIN, Math.min(x, maxLeft))
    const clampedTop = Math.max(VIEWPORT_EDGE_MARGIN, Math.min(y, maxTop))
    menu.style.left = `${clampedLeft}px`
    menu.style.top = `${clampedTop}px`
  }, [x, y])

  function moveFocus(delta: number): void {
    if (enabledIndexes.length === 0) return
    const currentPos = enabledIndexes.indexOf(focusedIndex)
    const basePos = currentPos === -1 ? 0 : currentPos
    const nextPos = (basePos + delta + enabledIndexes.length) % enabledIndexes.length
    const nextIndex = enabledIndexes[nextPos]
    setFocusedIndex(nextIndex)
    menuRef.current?.querySelectorAll<HTMLButtonElement>('[role="menuitem"]')[nextIndex]?.focus()
  }

  function activate(item: ContextMenuItem): void {
    if (item.disabled) return
    item.action()
    onClose()
  }

  function handleItemKeyDown(event: ReactKeyboardEvent<HTMLButtonElement>, item: ContextMenuItem): void {
    if (event.key === 'ArrowDown') {
      event.preventDefault()
      moveFocus(1)
    } else if (event.key === 'ArrowUp') {
      event.preventDefault()
      moveFocus(-1)
    } else if (event.key === 'Enter') {
      event.preventDefault()
      activate(item)
    }
  }

  function renderItem(item: ContextMenuItem, index: number) {
    const Icon = item.icon
    return (
      <button
        key={item.label}
        type="button"
        role="menuitem"
        disabled={item.disabled}
        title={item.tooltip}
        tabIndex={index === focusedIndex ? 0 : -1}
        className={cx('cfab-context-menu__item', item.destructive && 'cfab-context-menu__item--destructive')}
        onClick={() => activate(item)}
        onKeyDown={(event) => handleItemKeyDown(event, item)}
        onFocus={() => setFocusedIndex(index)}
      >
        {Icon && <Icon size={14} />}
        <span>{item.label}</span>
      </button>
    )
  }

  return (
    <div ref={menuRef} className="cfab-context-menu" style={{ left: x, top: y }} role="menu">
      {safeItems.map((item, index) => renderItem(item, index))}
      {destructiveItems.length > 0 && safeItems.length > 0 && (
        <div className="cfab-context-menu__divider" role="separator" />
      )}
      {destructiveItems.map((item, index) => renderItem(item, safeItems.length + index))}
    </div>
  )
}

export default ContextMenu

// A right-click menu; each caller supplies its own items.
import { Fragment, useEffect, useLayoutEffect, useRef, useState, type KeyboardEvent as ReactKeyboardEvent } from 'react'
import type { LucideIcon } from 'lucide-react'
import { cx } from './classNames'

/** Minimum gap in pixels between the menu and the window's edges. */
const VIEWPORT_EDGE_MARGIN = 4

export interface ContextMenuItem {
  label: string
  icon?: LucideIcon
  action: () => void
  /** Destructive items are styled as such and grouped at the bottom, whatever their order. */
  destructive?: boolean
  disabled?: boolean
  /** Puts a line above it. */
  isApart?: boolean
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

  const safeItems = items.filter((item) => !item.destructive)
  const destructiveItems = items.filter((item) => item.destructive)
  const ordered = [...safeItems, ...destructiveItems]
  const enabledIndexes = ordered
    .map((item, index) => (item.disabled ? -1 : index))
    .filter((index) => index >= 0)

  // Closing the menu gives focus back to what had it before.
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
      // eslint-disable-next-line react-hooks/set-state-in-effect
      setFocusedIndex(firstEnabled)
      menuRef.current?.querySelectorAll<HTMLButtonElement>('[role="menuitem"]')[firstEnabled]?.focus()
    }
    // Only on mount: a new `items` array must not move the focus.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  // Moves a menu that would overflow the window back inside, before the first paint.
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
      <Fragment key={item.label}>
        {item.isApart && <div className="cfab-context-menu__divider" role="separator" />}
        <button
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
      </Fragment>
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

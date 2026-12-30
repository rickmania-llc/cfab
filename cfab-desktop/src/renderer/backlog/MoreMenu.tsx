import { useCallback, useState } from 'react'
import { Ellipsis } from 'lucide-react'
import { ContextMenu, type ContextMenuItem } from '../components/shared'

/** What is needed seldom, behind one button. */
export function MoreMenu({ items }: { items: readonly ContextMenuItem[] }) {
  const [at, setAt] = useState<{ x: number; y: number } | null>(null)
  const close = useCallback(() => setAt(null), [])
  if (items.length === 0) return null
  return (
    <>
      <button
        type="button"
        className="cfab-backlog-icon"
        aria-label="More"
        title="More"
        aria-haspopup="menu"
        aria-expanded={at !== null}
        onClick={(event) => {
          const { left, bottom } = event.currentTarget.getBoundingClientRect()
          setAt({ x: left, y: bottom })
        }}
      >
        <Ellipsis size={14} aria-hidden="true" />
      </button>
      {at && <ContextMenu items={items} {...at} onClose={close} />}
    </>
  )
}

// The theme radiogroup. Arrow keys only move focus; Enter, Space or a click selects, which previews live.
import { useRef, useState, type KeyboardEvent } from 'react'
import { THEME_LIST, type ThemeSlug } from '../../../shared/themes'
import { ThemeCard } from './ThemeCard'

export interface ThemePickerProps {
  value: string
  onChange: (slug: ThemeSlug) => void
}

export function ThemePicker({ value, onChange }: ThemePickerProps) {
  const selectedIndex = Math.max(0, THEME_LIST.findIndex((theme) => theme.slug === value))
  const [focusIndex, setFocusIndex] = useState(selectedIndex)
  const cardRefs = useRef<(HTMLButtonElement | null)[]>([])

  function handleKeyDown(event: KeyboardEvent<HTMLDivElement>): void {
    const count = THEME_LIST.length
    let next: number | null = null
    if (event.key === 'ArrowRight' || event.key === 'ArrowDown') next = (focusIndex + 1) % count
    else if (event.key === 'ArrowLeft' || event.key === 'ArrowUp') next = (focusIndex - 1 + count) % count
    else if (event.key === 'Home') next = 0
    else if (event.key === 'End') next = count - 1
    if (next === null) return
    event.preventDefault()
    setFocusIndex(next)
    cardRefs.current[next]?.focus()
  }

  return (
    <div
      role="radiogroup"
      aria-label="Theme"
      className="cfab-theme-picker"
      onKeyDown={handleKeyDown}
      onBlur={(event) => {
        // Tabbing back into the group lands on the selected card.
        if (!event.currentTarget.contains(event.relatedTarget)) setFocusIndex(selectedIndex)
      }}
    >
      {THEME_LIST.map((theme, index) => (
        <ThemeCard
          key={theme.slug}
          ref={(element) => {
            cardRefs.current[index] = element
          }}
          theme={theme}
          selected={theme.slug === value}
          tabIndex={index === focusIndex ? 0 : -1}
          onSelect={() => {
            setFocusIndex(index)
            onChange(theme.slug)
          }}
          onFocus={() => setFocusIndex(index)}
        />
      ))}
    </div>
  )
}

export default ThemePicker

// Tabs / TabsList / Tab / TabPanel (RD d8-shared-primitives R1). Ported
// verbatim from `components/ui/Tabs.tsx` (re-implemented, never imported) --
// the same context-based compound (a private `TabsContext` + `useTabs()`
// that throws outside `Tabs`), same prop names (`Tab`/`TabPanel`, not
// `TabsTrigger`/`TabsContent`), already ARIA-accessible (`role="tablist"` /
// `"tab"` / `"tabpanel"` + `aria-selected`).
//
// These are the **in-document** tabs (catalog 3.3) -- styled in
// `shared.css` (`.cfab-tabs__*`) to read visually distinct from Dockview's
// own panel-tab chrome (`dockviewTheme.css`'s `--dv-*` tab variables): no
// shared class names, no shared CSS custom properties between the two.
import { createContext, useContext, type ReactNode } from 'react'
import { cx } from './classNames'

interface TabsContextValue {
  value: string
  onChange: (value: string) => void
}

const TabsContext = createContext<TabsContextValue | null>(null)

function useTabs(): TabsContextValue {
  const context = useContext(TabsContext)
  if (!context) {
    throw new Error('Tab components must be used within Tabs')
  }
  return context
}

export interface TabsProps {
  value: string
  onChange: (value: string) => void
  children: ReactNode
  className?: string
}

export function Tabs({ value, onChange, children, className }: TabsProps) {
  return (
    <TabsContext.Provider value={{ value, onChange }}>
      <div className={cx('cfab-tabs', className)}>{children}</div>
    </TabsContext.Provider>
  )
}

export interface TabsListProps {
  children: ReactNode
  className?: string
}

export function TabsList({ children, className }: TabsListProps) {
  return (
    <div className={cx('cfab-tabs__list', className)} role="tablist">
      {children}
    </div>
  )
}

export interface TabProps {
  value: string
  children: ReactNode
  className?: string
}

export function Tab({ value, children, className }: TabProps) {
  const { value: selectedValue, onChange } = useTabs()
  const isSelected = selectedValue === value

  return (
    <button
      type="button"
      role="tab"
      aria-selected={isSelected}
      onClick={() => onChange(value)}
      className={cx('cfab-tabs__tab', isSelected && 'cfab-tabs__tab--active', className)}
    >
      {children}
    </button>
  )
}

export interface TabPanelProps {
  value: string
  children: ReactNode
  className?: string
}

export function TabPanel({ value, children, className }: TabPanelProps) {
  const { value: selectedValue } = useTabs()

  if (selectedValue !== value) {
    return null
  }

  return (
    <div role="tabpanel" className={cx('cfab-tabs__panel', className)}>
      {children}
    </div>
  )
}

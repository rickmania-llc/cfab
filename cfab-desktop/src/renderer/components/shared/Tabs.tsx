// Tabs inside a document, styled to read apart from Dockview's panel tabs.
import { createContext, useContext, useId, type ComponentPropsWithRef, type KeyboardEvent, type ReactNode } from 'react'
import { tabAfter } from '../../../shared/tabKeys'
import { cx } from './classNames'

interface TabsContextValue {
  value: string
  onChange: (value: string) => void
  /** Begins the IDs that tie a tab to its panel. */
  id: string
}

const TabsContext = createContext<TabsContextValue | null>(null)

function useTabs(): TabsContextValue {
  const context = useContext(TabsContext)
  if (!context) {
    throw new Error('Tab components must be used within Tabs')
  }
  return context
}

export interface TabsProps extends Omit<ComponentPropsWithRef<'div'>, 'onChange'> {
  value: string
  onChange: (value: string) => void
}

export function Tabs({ value, onChange, children, className, ...rest }: TabsProps) {
  const id = useId()
  return (
    <TabsContext.Provider value={{ value, onChange, id }}>
      <div {...rest} className={cx('cfab-tabs', className)}>{children}</div>
    </TabsContext.Provider>
  )
}

export interface TabsListProps {
  children: ReactNode
  className?: string
}

export function TabsList({ children, className }: TabsListProps) {
  const { value, onChange } = useTabs()

  function handleKeyDown(event: KeyboardEvent<HTMLDivElement>): void {
    if (event.ctrlKey || event.altKey || event.metaKey || event.shiftKey) return
    const tabs = [...event.currentTarget.querySelectorAll<HTMLElement>('[role="tab"]')]
    const next = tabAfter(event.key, value, tabs.map((tab) => tab.dataset.value ?? ''))
    if (next === null) return
    event.preventDefault()
    onChange(next)
    tabs.find((tab) => tab.dataset.value === next)?.focus()
  }

  return (
    <div className={cx('cfab-tabs__list', className)} role="tablist" onKeyDown={handleKeyDown}>
      {children}
    </div>
  )
}

export interface TabProps {
  value: string
  children: ReactNode
  className?: string
  /** For a tab whose number alone would say too little. */
  label?: string
}

export function Tab({ value, children, className, label }: TabProps) {
  const { value: selectedValue, onChange, id } = useTabs()
  const isSelected = selectedValue === value

  return (
    <button
      type="button"
      role="tab"
      id={`${id}-tab-${value}`}
      data-value={value}
      aria-label={label}
      aria-selected={isSelected}
      aria-controls={isSelected ? `${id}-panel-${value}` : undefined}
      tabIndex={isSelected ? 0 : -1}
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
  const { value: selectedValue, id } = useTabs()

  if (selectedValue !== value) {
    return null
  }

  return (
    <div role="tabpanel" id={`${id}-panel-${value}`} aria-labelledby={`${id}-tab-${value}`} className={cx('cfab-tabs__panel', className)}>
      {children}
    </div>
  )
}

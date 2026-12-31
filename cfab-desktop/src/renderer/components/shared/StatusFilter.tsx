import type { ReactNode } from 'react'
import { Archive, Circle } from 'lucide-react'
import { cx } from './classNames'

export type StatusFilterMode = 'active' | 'archived'

export interface JoinedButton<Value extends string> {
  value: Value
  label: ReactNode
  isOn: boolean
  icon?: ReactNode
  count?: number
  title?: string
}

export interface JoinedButtonsProps<Value extends string> {
  label: string
  buttons: readonly JoinedButton<Value>[]
  onChoose: (value: Value) => void
}

/** A row of joined buttons, of which one or several are on. */
export function JoinedButtons<Value extends string>({ label, buttons, onChoose }: JoinedButtonsProps<Value>) {
  return (
    <div className="cfab-segmented" role="group" aria-label={label}>
      {buttons.map(({ value, label: text, isOn, icon, count, title }) => (
        <button key={value} type="button" aria-pressed={isOn} title={title} className={cx('cfab-segmented__btn', isOn && 'cfab-segmented__btn--active')} onClick={() => onChoose(value)}>
          {icon}
          <span>{text}</span>
          {count !== undefined && <span className="cfab-segmented__count">{count}</span>}
        </button>
      ))}
    </div>
  )
}

export interface StatusFilterProps {
  value: StatusFilterMode
  onChange: (filter: StatusFilterMode) => void
}

/** The Active/Archived toggle of the planning navigator and board. */
export function StatusFilter({ value, onChange }: StatusFilterProps) {
  return (
    <JoinedButtons
      label="Status"
      onChoose={onChange}
      buttons={[
        { value: 'active', label: 'Active', isOn: value === 'active', icon: <Circle size={14} aria-hidden="true" />, title: 'Show active epics' },
        { value: 'archived', label: 'Archived', isOn: value === 'archived', icon: <Archive size={14} aria-hidden="true" />, title: 'Show archived epics' }
      ]}
    />
  )
}

export default StatusFilter

import { relativeTime } from '../../code/relativeTime'

export interface RelativeDateProps {
  at: string | null
  className?: string
}

/** A relative date with the exact time as its title; an unparseable date shows its raw text. */
export function RelativeDate({ at, className }: RelativeDateProps) {
  if (!at) return null
  const ms = Date.parse(at)
  return (
    <span className={className} title={at}>
      {Number.isNaN(ms) ? at : relativeTime(ms / 1000)}
    </span>
  )
}

export default RelativeDate

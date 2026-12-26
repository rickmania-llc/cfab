// agentTypeIcon (RD d9-terminal-dock R3/R6) -- the one place that maps a
// `SessionAgentType` to its icon + a human label, shared by
// `TerminalTabStrip` (R3), `agents/SessionRow` and `agents/QuickActionButton`
// (R6) -- the same icon vocabulary the RD's own "agent icon" phrasing
// repeats across every one of those components, so it is defined once here
// rather than three times. Mirrors the ActivityRail's own K/P/F icon
// choices (`ClipboardList`=planning, `BookOpen`=knowledge, `Factory`=factory)
// so a session's icon reads consistently with the rail icon that opens its
// domain; `review` and `shell` have no rail equivalent, so their glyphs are a
// free choice.
import { BookOpen, ClipboardList, Factory, ShieldCheck, Terminal as TerminalIcon, type LucideIcon } from 'lucide-react'
import type { SessionAgentType } from '../../shared/ipc'

export const AGENT_TYPE_ICONS: Record<SessionAgentType, LucideIcon> = {
  planner: ClipboardList,
  knowledge: BookOpen,
  factory: Factory,
  review: ShieldCheck,
  shell: TerminalIcon
}

export const AGENT_TYPE_LABELS: Record<SessionAgentType, string> = {
  planner: 'Planner',
  knowledge: 'Knowledge',
  factory: 'Factory',
  review: 'Review',
  shell: 'Shell'
}

// The icon and label of each session type; the icons match the ActivityRail's for the same domain.
import { BookOpen, Bot, ClipboardList, Factory, ListTree, ShieldCheck, Terminal as TerminalIcon, type LucideIcon } from 'lucide-react'
import type { SessionAgentType } from '../../shared/ipc'

export const AGENT_TYPE_ICONS: Record<SessionAgentType, LucideIcon> = {
  planner: ClipboardList,
  knowledge: BookOpen,
  index: ListTree,
  factory: Factory,
  review: ShieldCheck,
  agent: Bot,
  shell: TerminalIcon
}

export const AGENT_TYPE_LABELS: Record<SessionAgentType, string> = {
  planner: 'Planner',
  knowledge: 'Knowledge',
  index: 'Index',
  factory: 'Factory',
  review: 'Review',
  agent: 'Agent',
  shell: 'Shell'
}

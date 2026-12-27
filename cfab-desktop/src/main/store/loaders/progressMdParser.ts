// Reads requirement checkpoints from a run's progress.md, for a run-state.json that has no requirement list.
// Same format and status mapping as the CLI's factory_bookkeeping/progress.py: change both together.
import type { FactoryRequirement, RequirementStatus } from '@shared/types/factory'

const REQUIREMENT_COUNT_RE = /<!--\s*requirement_count:\s*(\d+)\s*-->/
const CHECKPOINT_HEADER_RE = /^##\s*Requirement\s+(\d+)\s*:\s*(.+?)\s*$/gm
const STATUS_RE = /-\s*\*\*Status\*\*:\s*(complete|in_progress|blocked)/i

// There is no `blocked` status here, so it shows as `failed`: the requirement is not moving.
const STATUS_MAP: Record<string, RequirementStatus> = {
  complete: 'complete',
  in_progress: 'in_progress',
  blocked: 'failed'
}

interface HeaderMatch {
  id: number
  title: string
  /** Where the checkpoint body starts. */
  bodyStart: number
  /** Where the previous checkpoint's body ends. */
  matchStart: number
}

function findHeaders(text: string): HeaderMatch[] {
  const headers: HeaderMatch[] = []
  let match: RegExpExecArray | null
  CHECKPOINT_HEADER_RE.lastIndex = 0
  while ((match = CHECKPOINT_HEADER_RE.exec(text)) !== null) {
    const id = Number(match[1])
    if (!Number.isFinite(id)) continue
    headers.push({
      id,
      title: match[2].trim(),
      bodyStart: match.index + match[0].length,
      matchStart: match.index
    })
  }
  return headers
}

/**
 * With a `requirement_count` header, requirements that have no checkpoint yet are listed as pending. Never throws.
 */
export function parseProgressMd(text: string): FactoryRequirement[] {
  if (!text || !text.trim()) return []

  const countMatch = REQUIREMENT_COUNT_RE.exec(text)
  let requirementCount: number | undefined
  if (countMatch) {
    const parsed = Number(countMatch[1])
    if (Number.isFinite(parsed) && parsed > 0) requirementCount = parsed
  }

  const headers = findHeaders(text)
  const checkpoints = new Map<number, FactoryRequirement>()

  headers.forEach((header, index) => {
    const bodyEnd = index + 1 < headers.length ? headers[index + 1].matchStart : text.length
    const body = text.slice(header.bodyStart, bodyEnd)
    const statusMatch = STATUS_RE.exec(body)
    const rawStatus = statusMatch ? statusMatch[1].toLowerCase() : undefined
    const status: RequirementStatus = rawStatus ? (STATUS_MAP[rawStatus] ?? 'in_progress') : 'in_progress'
    // For a duplicate header, the last one wins.
    checkpoints.set(header.id, { id: header.id, title: header.title, status })
  })

  if (requirementCount !== undefined) {
    for (let id = 1; id <= requirementCount; id += 1) {
      if (!checkpoints.has(id)) checkpoints.set(id, { id, title: '', status: 'pending' })
    }
  }

  return [...checkpoints.keys()].sort((a, b) => a - b).map((id) => checkpoints.get(id) as FactoryRequirement)
}

// progress.md parser (R-D2, d16-desktop-punch-list) -- the desktop-side
// INTERIM fallback for a CLI-launched run whose `run-state.json` predates
// R-D1 (the CLI-side factory_bookkeeping mirror, `cfab/deploy/cfab/
// templates/factory/factory_bookkeeping/progress.py`). Parses the SAME
// factory-execute-authored checkpoint format that module parses, into the
// SAME `FactoryRequirement[]` shape (`shared/types/factory.ts`) --
// independently, not by importing Python, but the two are kept in lockstep
// by inspection (mirror any format change in both places).
//
// Format parsed (`deploy/cfab/templates/factory/prompt_templates/
// init.md` writes the header; `.../execute.md` appends each checkpoint)::
//
//   <!-- requirement_count: N -->
//
//   ## Requirement 1: [Title from plan]
//
//   - **Status**: complete
//   - **Files modified**: ...
//   - **Notes**: ...
//
// Never throws -- an unparseable/empty string degrades to `[]`, exactly
// like every other loader in this module tree's "typed empty, never
// throw" discipline (`storeIo.ts`'s own doc comment).
import type { FactoryRequirement, RequirementStatus } from '@shared/types/factory'

const REQUIREMENT_COUNT_RE = /<!--\s*requirement_count:\s*(\d+)\s*-->/
const CHECKPOINT_HEADER_RE = /^##\s*Requirement\s+(\d+)\s*:\s*(.+?)\s*$/gm
const STATUS_RE = /-\s*\*\*Status\*\*:\s*(complete|in_progress|blocked)/i

// progress.md's own checkpoint vocabulary (execute.md's "Status values:
// complete, in_progress, blocked") -> the desktop's frozen
// `RequirementStatus` enum. `blocked` has no 1:1 desktop status; `failed`
// is the closest existing semantic (not silently making progress) rather
// than inventing a 5th value elsewhere in the app doesn't know how to
// render. Mirrors `progress.py`'s own `_STATUS_MAP` verbatim.
const STATUS_MAP: Record<string, RequirementStatus> = {
  complete: 'complete',
  in_progress: 'in_progress',
  blocked: 'failed'
}

interface HeaderMatch {
  id: number
  title: string
  /** Index just past this header's own line -- where its checkpoint body starts. */
  bodyStart: number
  /** Index where this header's own match started -- the previous checkpoint's body ends here. */
  matchStart: number
}

function findHeaders(text: string): HeaderMatch[] {
  const headers: HeaderMatch[] = []
  let match: RegExpExecArray | null
  // Reset lastIndex -- this regex is a module-level `g` singleton, reused
  // across calls; a prior call's exec loop always runs to completion
  // (null), so `lastIndex` is already 0 on entry, but resetting explicitly
  // guards against any future refactor that breaks out early.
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
 * Parses `progress.md`'s full text into a `FactoryRequirement[]` list --
 * one entry per requirement mentioned in the file, PLUS a synthetic
 * `'pending'` entry for every requirement id `1..N` (from the
 * `<!-- requirement_count: N -->` header) with no checkpoint yet, when
 * that header is present and parses as a positive integer. Returns `[]`
 * for empty/unparseable input -- never throws.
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
    // This checkpoint's own body runs from the end of its header line to
    // the start of the NEXT header (or end of file) -- never let a later
    // requirement's status line bleed backward into an earlier one.
    const bodyEnd = index + 1 < headers.length ? headers[index + 1].matchStart : text.length
    const body = text.slice(header.bodyStart, bodyEnd)
    const statusMatch = STATUS_RE.exec(body)
    const rawStatus = statusMatch ? statusMatch[1].toLowerCase() : undefined
    const status: RequirementStatus = rawStatus ? (STATUS_MAP[rawStatus] ?? 'in_progress') : 'in_progress'
    // A duplicate header -- last one in the file wins (same convention as
    // `progress.py`).
    checkpoints.set(header.id, { id: header.id, title: header.title, status })
  })

  if (requirementCount !== undefined) {
    for (let id = 1; id <= requirementCount; id += 1) {
      if (!checkpoints.has(id)) checkpoints.set(id, { id, title: '', status: 'pending' })
    }
  }

  return [...checkpoints.keys()].sort((a, b) => a - b).map((id) => checkpoints.get(id) as FactoryRequirement)
}

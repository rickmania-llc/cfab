import type { AgentModelCapability } from '../../shared/agentLaunch'
import type { ParsedClientCapabilities } from './claudeCapabilities'
import { capabilityEfforts } from './capabilityValidation'

const MAX_OUTPUT_BYTES = 524_288
const MODEL_ID = /^[A-Za-z0-9][A-Za-z0-9._-]{0,255}$/
// eslint-disable-next-line no-control-regex
const ANSI_ESCAPE = /\x1B\[[0-9;?]*[ -/]*[@-~]/g

function cleanLine(raw: string): string {
  // `agy models` writes carriage-return spinner frames before the first row.
  const withoutAnsi = raw.replace(ANSI_ESCAPE, '')
  const lastCr = withoutAnsi.lastIndexOf('\r')
  return (lastCr >= 0 ? withoutAnsi.slice(lastCr + 1) : withoutAnsi).trim()
}

/**
 * Parses `agy models` (two-column `<id>  <label>` text) and `agy --help`
 * (`--effort ... (low|medium|high|xhigh|max)`).
 */
export function parseAgyCapabilities(modelsOutput: string, helpOutput: string): ParsedClientCapabilities {
  if (Buffer.byteLength(modelsOutput, 'utf8') > MAX_OUTPUT_BYTES) {
    throw new Error('Antigravity capability response exceeded 512 KiB')
  }
  if (Buffer.byteLength(helpOutput, 'utf8') > MAX_OUTPUT_BYTES) {
    throw new Error('Antigravity help output exceeded 512 KiB')
  }

  const efforts = parseAgyEfforts(helpOutput)
  const models: AgentModelCapability[] = []
  const seen = new Set<string>()

  for (const rawLine of modelsOutput.split('\n')) {
    const line = cleanLine(rawLine)
    if (!line) continue
    const match = line.match(/^(\S+)(?:\s{2,}(.+)|\s+(.+))?$/)
    if (!match) continue
    const id = match[1]
    if (!MODEL_ID.test(id)) continue
    // Ignore spinner/status text if any survived without a carriage return.
    if (id === 'Fetching' || id === 'Available' || id === 'Models:') continue
    const label = (match[2] ?? match[3] ?? id).trim() || id
    if (seen.has(id)) continue
    if (models.length >= 100) throw new Error('Antigravity returned more than 100 models')
    seen.add(id)
    models.push({ id, label: label.slice(0, 256), efforts: [...efforts] })
  }

  if (models.length === 0) throw new Error('Antigravity returned no supported models')
  return { models }
}

/** A missing or reshaped `--effort` help entry yields no explicit efforts rather than guessed ones. */
export function parseAgyEfforts(helpOutput: string): string[] {
  const flag = helpOutput.search(/(^|\s)--effort\s/)
  if (flag < 0) return []
  const listed = helpOutput.slice(flag, flag + 400).match(/\(([^)]*)\)/)?.[1]
  if (!listed) return []
  return capabilityEfforts(
    listed.split(/[|,]/).map((effort) => effort.trim()).filter(Boolean),
    'Antigravity effort levels'
  )
}

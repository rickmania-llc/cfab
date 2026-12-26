import type { AgentModelCapability } from '../../shared/agentLaunch'
import { capabilityEfforts, capabilityObject } from './capabilityValidation'

export interface ParsedClientCapabilities {
  models: AgentModelCapability[]
  defaultModel?: string
  providerClass?: string
}

const MAX_OUTPUT_BYTES = 524_288
const MODEL_ALIAS = /^[A-Za-z0-9][A-Za-z0-9._[\]-]{0,255}$/
const FULL_MODEL_ID_SUFFIX = /,?\s*or a full model ID\.?\s*$/i
// `default` is Claude's own default resolution, which the modal already
// represents as Use CLI default; `ultracode` changes workflow behavior.
const EXCLUDED_ALIASES = new Set(['default', 'ultracode'])

/**
 * Claude exposes no structured catalog: local `/model` reports its aliases as
 * text and `--help` lists one effort set for every model. Effective default
 * model is only a display name, so it is never reported as `defaultModel`.
 */
export function parseClaudeCapabilities(modelOutput: string, helpOutput: string): ParsedClientCapabilities {
  if (Buffer.byteLength(modelOutput, 'utf8') > MAX_OUTPUT_BYTES) throw new Error('Claude capability response exceeded 512 KiB')
  if (Buffer.byteLength(helpOutput, 'utf8') > MAX_OUTPUT_BYTES) throw new Error('Claude help output exceeded 512 KiB')
  const parsed: unknown = JSON.parse(modelOutput)
  // A user `--verbose` extra turns the JSON output into an event array whose
  // final `result` event carries the same envelope.
  const envelope = capabilityObject(
    Array.isArray(parsed)
      ? parsed.findLast((event: unknown) => (event as { type?: unknown } | null)?.type === 'result')
      : parsed,
    'Claude capability response'
  )
  if (envelope.is_error === true || envelope.error != null) throw new Error('Claude capability discovery returned an error')
  if (envelope.local_command !== undefined && envelope.local_command !== 'model') {
    throw new Error('Claude capability response was not produced by the local /model command')
  }
  if (typeof envelope.result !== 'string') throw new Error('Claude capability result must be /model text')
  const available = envelope.result.match(/^.*\bAvailable:\s*(.+)$/m)?.[1]
  if (!available) throw new Error('Claude capability result did not list available models')

  const efforts = parseClaudeEfforts(helpOutput)
  const models: AgentModelCapability[] = []
  const seen = new Set<string>()
  for (const raw of available.replace(FULL_MODEL_ID_SUFFIX, '').replace(/\.\s*$/, '').split(',')) {
    const alias = raw.trim().replace(/^or\s+/, '')
    if (!MODEL_ALIAS.test(alias)) throw new Error(`Claude listed an unrecognized model alias: ${alias.slice(0, 64)}`)
    if (EXCLUDED_ALIASES.has(alias) || seen.has(alias)) continue
    if (models.length >= 100) throw new Error('Claude returned more than 100 models')
    seen.add(alias)
    models.push({ id: alias, label: alias, efforts: [...efforts] })
  }
  if (models.length === 0) throw new Error('Claude returned no supported models')
  return { models }
}

/** A missing or reshaped `--effort` help entry yields no explicit efforts rather than guessed ones. */
export function parseClaudeEfforts(helpOutput: string): string[] {
  const flag = helpOutput.search(/(^|\s)--effort\s/)
  if (flag < 0) return []
  const listed = helpOutput.slice(flag, flag + 400).match(/\(([^)]*)\)/)?.[1]
  if (!listed) return []
  return capabilityEfforts(
    listed.split(',').map((effort) => effort.trim()).filter(Boolean),
    'Claude effort levels'
  )
}

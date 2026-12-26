import type { ParsedClientCapabilities } from './claudeCapabilities'
import { capabilityBoolean, capabilityEfforts, capabilityObject, capabilityString } from './capabilityValidation'

export interface CodexRpcResponse {
  id?: number | string
  result?: unknown
  error?: unknown
}

/** Normalizes compatible app-server model/list pages independently of CLI version. */
export function parseCodexCapabilityPages(
  pages: readonly unknown[],
  providerClass?: string
): ParsedClientCapabilities {
  if (pages.length === 0 || pages.length > 5) throw new Error('Codex capability pagination was incomplete')
  if (Buffer.byteLength(JSON.stringify(pages), 'utf8') > 524_288) throw new Error('Codex capability response exceeded 512 KiB')
  const models: ParsedClientCapabilities['models'] = []
  const seen = new Set<string>()
  let defaultModel: string | undefined
  for (let index = 0; index < pages.length; index += 1) {
    const record = capabilityObject(pages[index], 'Codex model/list page')
    if (record.error != null) throw new Error('Codex capability discovery returned an error')
    const entries = record.data === undefined ? record.models : record.data
    if (!Array.isArray(entries)) throw new Error('Codex model/list page omitted data')
    if (entries.length > 100) throw new Error('Codex returned more than 100 models in a page')
    for (const entry of entries) {
      const model = capabilityObject(entry, 'Codex model entry')
      const id = capabilityString(model.id, 'Codex model ID')
      if (capabilityBoolean(model.hidden, 'Codex model hidden') || seen.has(id)) continue
      if (models.length >= 100) throw new Error('Codex returned more than 100 visible models')
      const efforts = capabilityEfforts(model.supportedReasoningEfforts, 'Codex model efforts', true)
      const isDefault = capabilityBoolean(model.isDefault, 'Codex model isDefault')
      seen.add(id)
      if (isDefault) defaultModel = id
      models.push({
        id,
        label: model.displayName === undefined ? id : capabilityString(model.displayName, 'Codex model label'),
        efforts,
        isDefault
      })
    }
    const nextCursor = record.nextCursor ?? record.next_cursor ?? null
    if (nextCursor !== null) capabilityString(nextCursor, 'Codex pagination cursor')
    if (index < pages.length - 1 && nextCursor === null) throw new Error('Codex model/list continued after its final page')
    if (index === pages.length - 1 && nextCursor !== null) throw new Error('Codex model/list final cursor was not null')
  }
  if (models.length === 0) throw new Error('Codex returned no visible models')
  return { models, defaultModel, providerClass }
}

// Narrowing for the epic bundle wire shapes, shared by the dialogs and the contract harness.

import type { EpicExportData, EpicImportApplyExtra, EpicImportPreviewData } from './types/bundle'

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
}

/** The bundle kind a preview reports; a CLI from before epic bundles sends no `content`, and only knowledge then. */
export function previewContent(data: unknown): string[] {
  if (!isRecord(data) || !Array.isArray(data.content)) return ['knowledge']
  return data.content.filter((value): value is string => typeof value === 'string')
}

export function isEpicContent(content: readonly string[]): boolean {
  return content.length === 1 && content[0] === 'epic'
}

export function hasBacklogs(content: readonly string[]): boolean {
  return content.includes('backlogs')
}

export function asEpicExportData(data: unknown): EpicExportData | null {
  if (!isRecord(data) || !Array.isArray(data.content) || !isEpicContent(data.content)) return null
  if (!Array.isArray(data.features) || !Array.isArray(data.quests)) return null
  return data as unknown as EpicExportData
}

export function asEpicImportPreviewData(data: unknown): EpicImportPreviewData | null {
  if (!isRecord(data) || data.mode !== 'preview' || !isEpicContent(previewContent(data))) return null
  if (!isRecord(data.epic) || !Array.isArray(data.features) || !Array.isArray(data.quests)) return null
  return data as unknown as EpicImportPreviewData
}

/** An epic apply nests its report under `extra`, so it reaches the renderer as `extra.extra`. */
export function asEpicImportApplyExtra(extra: Record<string, unknown> | undefined): EpicImportApplyExtra | null {
  const nested = isRecord(extra) ? extra.extra : undefined
  if (!isRecord(nested) || !isRecord(nested.features) || !isRecord(nested.quests)) return null
  if (!Array.isArray(nested.local_features_updated)) return null
  return nested as unknown as EpicImportApplyExtra
}

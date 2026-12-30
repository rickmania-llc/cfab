// Pure helpers for the Export and Import dialogs: names, integration inclusion, decisions and wire narrowing.

import type { CliErrorDetails } from '../../../shared/types/cli'
import type {
  BundleAction,
  ExportData,
  ImportApplyExtra,
  ImportDecisions,
  ImportIntegrationRow,
  ImportPartialFailure,
  ImportProjectRow,
  KnowledgeImportPreviewData,
  ResidueItem
} from '../../../shared/types/bundle'
import type { Integration } from '../../../shared/types/knowledge'

export {
  asEpicExportData,
  asEpicImportApplyExtra,
  asEpicImportPreviewData,
  hasBacklogs,
  isEpicContent,
  previewContent
} from '../../../shared/bundleShapes'

export const ZIP_FILTERS = [{ name: 'CFAB bundle', extensions: ['zip'] }]

/** The default file name the export save dialog proposes, dated in local time. */
export function defaultExportFileName(now: Date = new Date()): string {
  const pad = (n: number): string => String(n).padStart(2, '0')
  return `cfab-export-${now.getFullYear()}-${pad(now.getMonth() + 1)}-${pad(now.getDate())}.zip`
}

/** The default file name the epic export save dialog proposes, dated in local time. */
export function defaultEpicExportFileName(slug: string, now: Date = new Date()): string {
  const pad = (n: number): string => String(n).padStart(2, '0')
  return `cfab-epic-${slug}-${now.getFullYear()}-${pad(now.getMonth() + 1)}-${pad(now.getDate())}.zip`
}

export interface IntegrationInclusion {
  included: string[]
  excluded: { id: string; missing: string[] }[]
}

/** Which integrations an export of *selectedIds* carries: exactly those whose participants are all selected. */
export function integrationInclusion(integrations: Integration[], selectedIds: ReadonlySet<string>): IntegrationInclusion {
  const result: IntegrationInclusion = { included: [], excluded: [] }
  for (const integration of integrations) {
    const missing = integration.projects.filter((id) => !selectedIds.has(id))
    if (integration.projects.length > 0 && missing.length === 0) result.included.push(integration.id)
    else result.excluded.push({ id: integration.id, missing })
  }
  return result
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
}

/** Narrows an export envelope's `data` to `ExportData`, or `null` when it does not have that shape. */
export function asExportData(data: unknown): ExportData | null {
  if (!isRecord(data) || typeof data.out !== 'string' || !Array.isArray(data.projects)) return null
  return data as unknown as ExportData
}

/** The residue list a residue-gated export failure carries in its details, or `null` for any other failure. */
export function residueFromDetails(details: CliErrorDetails | undefined): ResidueItem[] | null {
  const residue = details?.residue
  return Array.isArray(residue) ? (residue as ResidueItem[]) : null
}

export function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`
}

/** A preview row with the action currently chosen for it in the dialog. */
export interface ChosenRow<T> {
  row: T
  action: BundleAction
}

/** Blocking participants: new projects set to skip, and ones the preview found in neither bundle nor store. */
export function integrationBlockedBy(
  integration: ImportIntegrationRow,
  projectRows: ChosenRow<ImportProjectRow>[]
): string[] {
  const inBundle = new Map(projectRows.map((chosen) => [chosen.row.id, chosen]))
  return integration.projects.filter((id) => {
    const chosen = inBundle.get(id)
    if (!chosen) return integration.blocked_by.includes(id)
    return chosen.row.class === 'new' && chosen.action === 'skip'
  })
}

export interface ChosenRows {
  projects: ChosenRow<ImportProjectRow>[]
  integrations: ChosenRow<ImportIntegrationRow>[]
}

export function buildImportDecisions(rows: ChosenRows, planningReplace: boolean): ImportDecisions {
  return {
    projects: Object.fromEntries(rows.projects.map((chosen) => [chosen.row.id, chosen.action])),
    integrations: Object.fromEntries(rows.integrations.map((chosen) => [chosen.row.id, chosen.action])),
    planning: planningReplace ? 'replace' : 'skip'
  }
}

export function asImportPreviewData(data: unknown): KnowledgeImportPreviewData | null {
  if (!isRecord(data) || data.mode !== 'preview' || !Array.isArray(data.projects) || !Array.isArray(data.integrations)) {
    return null
  }
  return data as unknown as KnowledgeImportPreviewData
}

export function asImportApplyExtra(extra: Record<string, unknown> | undefined): ImportApplyExtra | null {
  if (!isRecord(extra) || !isRecord(extra.integrations) || !Array.isArray(extra.unresolved_locally)) return null
  return extra as unknown as ImportApplyExtra
}

/** The committed / failed / not-applied report of an apply that failed part-way, if the error carries one. */
export function asPartialFailure(details: CliErrorDetails | undefined): ImportPartialFailure | null {
  if (!isRecord(details) || !isRecord(details.committed) || !isRecord(details.failed) || !isRecord(details.not_applied)) {
    return null
  }
  return details as unknown as ImportPartialFailure
}

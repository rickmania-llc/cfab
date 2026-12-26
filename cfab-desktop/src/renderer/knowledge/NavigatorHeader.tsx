// The knowledge navigator's header: title, local tree filter, and the board, graph, export, import and refresh actions.
import { useState } from 'react'
import { Download, LayoutGrid, RefreshCw, Upload, Waypoints } from 'lucide-react'
import { SearchField } from '../components/shared'
import { openKnowledgeBoardPanel, openKnowledgeGraphPanel } from '../workbench/openEntity'
import type { VerbCapabilityMap } from '../../shared/types/cli'
import type { Integration, ProjectSummary } from '../../shared/types/knowledge'
import { ExportDialog } from './bundle/ExportDialog'
import { ImportDialog } from './bundle/ImportDialog'
import { ZIP_FILTERS } from './bundle/bundleModel'
import './knowledge.css'

export interface NavigatorHeaderProps {
  filter: string
  onFilterChange: (value: string) => void
  capabilities: VerbCapabilityMap | null | undefined
  projects: ProjectSummary[]
  integrations: Integration[]
}

export function NavigatorHeader({ filter, onFilterChange, capabilities, projects, integrations }: NavigatorHeaderProps) {
  const [dialog, setDialog] = useState<'export' | null>(null)
  const [importFile, setImportFile] = useState<string | null>(null)
  const canExport = capabilities?.export?.available ?? false
  const canImport = capabilities?.['import preview']?.available ?? false

  async function handleImport(): Promise<void> {
    const file = await window.cfab.cli.pickOpenFile({ title: 'Import knowledge bundle', filters: ZIP_FILTERS })
    if (file) setImportFile(file)
  }

  function handleRefresh(): void {
    void window.cfab.watch.refresh()
  }

  return (
    <div className="cfab-navigator-header">
      <div className="cfab-navigator-header__row">
        <span className="cfab-navigator-header__title">Knowledge</span>
        <div className="cfab-navigator-header__toolbar">
          <button
            type="button"
            title="Open Knowledge Board"
            aria-label="Open Knowledge Board"
            onClick={() => openKnowledgeBoardPanel()}
          >
            <LayoutGrid size={14} />
          </button>
          <button type="button" title="Open Knowledge Graph" aria-label="Open Knowledge Graph" onClick={openKnowledgeGraphPanel}>
            <Waypoints size={14} />
          </button>
          <button
            type="button"
            title={canExport ? 'Export…' : 'Export needs a newer cfab'}
            aria-label="Export…"
            disabled={!canExport}
            onClick={() => setDialog('export')}
          >
            <Upload size={14} />
          </button>
          <button
            type="button"
            title={canImport ? 'Import…' : 'Import needs a newer cfab'}
            aria-label="Import…"
            disabled={!canImport}
            onClick={() => void handleImport()}
          >
            <Download size={14} />
          </button>
          <button type="button" title="Refresh" aria-label="Refresh" onClick={handleRefresh}>
            <RefreshCw size={14} />
          </button>
        </div>
      </div>
      <SearchField value={filter} onChange={onFilterChange} placeholder="Filter projects…" ariaLabel="Filter projects" />
      {dialog === 'export' && (
        <ExportDialog projects={projects} integrations={integrations} onClose={() => setDialog(null)} />
      )}
      {importFile && <ImportDialog file={importFile} onClose={() => setImportFile(null)} />}
    </div>
  )
}

export default NavigatorHeader

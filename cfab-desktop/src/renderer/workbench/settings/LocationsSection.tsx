// The Locations panel: the cfab directory override, the default terminal start directory and Project roots.
import { toastCliError } from '../../components/shared'
import { ProjectRootsEditor } from '../ProjectRootsEditor'
import { PathField } from './PathField'
import type { SettingsSectionContext } from './sectionRegistry'
import { settingsFieldId } from './settingsForm'

type PathKey = 'cfabDirOverride' | 'defaultCwd'

export function LocationsSection({ form, update, projectRoots, isSaving }: SettingsSectionContext) {
  // A picked path is an ordinary edit; a cancelled picker leaves the field as it was.
  async function browse(key: PathKey, title: string): Promise<void> {
    const current = form[key].trim()
    try {
      const picked = await window.cfab.cli.pickDirectory(current ? { title, defaultPath: current } : { title })
      if (picked !== null) update(key, picked)
    } catch (err) {
      toastCliError({ message: err instanceof Error ? err.message : String(err) })
    }
  }

  return (
    <div className="cfab-settings-dialog__section">
      <PathField
        id={settingsFieldId('cfabDirOverride')}
        label="cfab directory override"
        value={form.cfabDirOverride}
        placeholder="(default: ~/.cfab)"
        disabled={isSaving}
        onChange={(value) => update('cfabDirOverride', value)}
        onBrowse={() => void browse('cfabDirOverride', 'Choose cfab directory')}
      />

      <PathField
        id={settingsFieldId('defaultCwd')}
        label="Default terminal start directory"
        value={form.defaultCwd}
        placeholder="(default: ~ — but ~ re-asks folder trust every session)"
        disabled={isSaving}
        onChange={(value) => update('defaultCwd', value)}
        onBrowse={() => void browse('defaultCwd', 'Choose default terminal start directory')}
      />

      {projectRoots.available && projectRoots.state && (
        <ProjectRootsEditor
          roots={projectRoots.state.roots}
          expandedRoots={projectRoots.state.expandedRoots}
          configPath={projectRoots.state.configPath}
          warnings={projectRoots.state.warnings}
          loadError={projectRoots.state.loadError}
          disabled={isSaving}
          onChange={projectRoots.setRoots}
        />
      )}
    </div>
  )
}

export default LocationsSection

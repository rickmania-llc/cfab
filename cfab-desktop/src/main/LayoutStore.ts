import { app } from 'electron'
import { mkdir, readFile, rename, writeFile } from 'node:fs/promises'
import { join } from 'node:path'
import { LAYOUT_SCHEMA_VERSION, type VersionedLayoutBlob, type WorkbenchSessionState } from '../shared/ipc'

/**
 * Persists Dockview layout blobs to disk (RD d7-workbench-shell R5, grail
 * Recommendation 3; handoff §3.2) -- one JSON file per named layout under
 * the app's `userData` directory, separate from `SettingsStore`'s
 * `settings.json` and `WindowManager`'s `window-state.json`. Since the
 * perspective system's removal the reserved `CURRENT_SESSION_LAYOUT_NAME`
 * auto-save slot is the only layout ever written; stale perspective-era
 * files in `layouts/` are simply never read again.
 *
 * Every stored blob is version-tagged (`VersionedLayoutBlob.schemaVersion`)
 * and every read is wrapped in try/catch: a missing file, a JSON parse
 * failure, or a version mismatch all fall back to the injected
 * `shippedDefault` (constructor-injected, same convention as
 * `SessionRegistry.getSettings`/`WatcherService.getCfabDir` -- this
 * commit wires a placeholder; R6 replaces the wiring with the real shipped
 * Planning perspective, never editing this class's own logic). Never lets
 * a bad blob brick the workbench (grail Recommendation 3's resilience
 * keystone) -- this is the ONLY half of that guarantee LayoutStore itself
 * can enforce; the OTHER half (an unregistered `contentComponent` name in
 * an otherwise well-formed, current-version blob) is a renderer-only
 * concept (the panel registry) and is checked there
 * (`src/renderer/workbench/layoutPersistence.ts`).
 */
export class LayoutStore {
  private readonly layoutsDir: string
  private readonly shippedDefault: WorkbenchSessionState
  private persistSeq = 0

  constructor(options: { shippedDefault: WorkbenchSessionState; layoutsDir?: string }) {
    this.shippedDefault = options.shippedDefault
    this.layoutsDir = options.layoutsDir ?? join(app.getPath('userData'), 'layouts')
  }

  async save(name: string, state: WorkbenchSessionState): Promise<void> {
    const blob: VersionedLayoutBlob = {
      schemaVersion: LAYOUT_SCHEMA_VERSION,
      savedAt: Date.now(),
      layout: state
    }
    await mkdir(this.layoutsDir, { recursive: true })
    // Per-call unique tmp suffix (WindowManager/SettingsStore convention):
    // guards the shared-tmp-path race if two overlapping saves collide.
    // `seq` is read synchronously before any await.
    const seq = this.persistSeq++
    const filePath = this.pathFor(name)
    const tmpPath = `${filePath}.${seq}.tmp`
    await writeFile(tmpPath, JSON.stringify(blob, null, 2), 'utf-8')
    await rename(tmpPath, filePath)
  }

  /**
   * Never rejects -- any failure (missing file, parse error, version
   * mismatch) resolves the shipped default instead (grail Recommendation
   * 3). The renderer performs its own ADDITIONAL registry-compatibility
   * check on top of this (a well-formed, current-version blob can still
   * reference a panel-type name the CURRENT registry no longer has -- in
   * the dock blob OR in any universe record, since v3).
   *
   * D:17 R6: the version check is also what DISCARDS every v2 blob, once,
   * with no migration code -- a v2 payload is a bare `SerializedDockview`
   * describing a three-dock topology this app no longer has. The mechanism
   * is unchanged; only the payload widened.
   */
  async load(name: string): Promise<WorkbenchSessionState> {
    try {
      const raw = await readFile(this.pathFor(name), 'utf-8')
      const parsed = JSON.parse(raw) as Partial<VersionedLayoutBlob>
      if (parsed.schemaVersion !== LAYOUT_SCHEMA_VERSION || !parsed.layout) {
        throw new Error(
          `layout "${name}" has schemaVersion ${String(parsed.schemaVersion)}, expected ${LAYOUT_SCHEMA_VERSION}`
        )
      }
      return parsed.layout
    } catch (err) {
      if (!isEnoent(err)) {
        // eslint-disable-next-line no-console
        console.warn(`[layout] failed to load "${name}", falling back to the shipped default:`, err)
      }
      return this.shippedDefault
    }
  }

  private pathFor(name: string): string {
    // Layout names are app-generated (the reserved constant) -- sanitize
    // defensively anyway so a stray path separator can never escape
    // `layoutsDir`.
    const safeName = name.replace(/[/\\]/g, '_')
    return join(this.layoutsDir, `${safeName}.json`)
  }
}

function isEnoent(err: unknown): boolean {
  return (err as NodeJS.ErrnoException | undefined)?.code === 'ENOENT'
}

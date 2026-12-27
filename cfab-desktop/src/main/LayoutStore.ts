import { app } from 'electron'
import { mkdir, readFile, rename, writeFile } from 'node:fs/promises'
import { join } from 'node:path'
import { LAYOUT_SCHEMA_VERSION, type VersionedLayoutBlob, type WorkbenchSessionState } from '../shared/ipc'

/**
 * Saves workbench layouts as versioned JSON files under `userData/layouts`. A bad file never bricks the workbench:
 * `load` falls back to `shippedDefault`. Panel names the renderer no longer has are checked there
 * (`layoutPersistence.ts`).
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
    // A tmp path per call, so overlapping saves cannot rename each other's file away.
    const seq = this.persistSeq++
    const filePath = this.pathFor(name)
    const tmpPath = `${filePath}.${seq}.tmp`
    await writeFile(tmpPath, JSON.stringify(blob, null, 2), 'utf-8')
    await rename(tmpPath, filePath)
  }

  /** Never rejects: a missing, unreadable or other-version file gives the default. There is no migration. */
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
    // Names are app-made; separators are replaced anyway, so none can leave `layoutsDir`.
    const safeName = name.replace(/[/\\]/g, '_')
    return join(this.layoutsDir, `${safeName}.json`)
  }
}

function isEnoent(err: unknown): boolean {
  return (err as NodeJS.ErrnoException | undefined)?.code === 'ENOENT'
}

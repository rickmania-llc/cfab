import { app } from 'electron'
import { mkdir, readFile, rename, writeFile } from 'node:fs/promises'
import { dirname, join } from 'node:path'
import { DEFAULT_SETTINGS, type Settings, type SettingsPatch } from '../shared/ipc'
import {
  cloneAgentLaunchSettings,
  mergeAgentLaunchSettings,
  normalizeAgentLaunchSettings
} from '../shared/agentLaunch'
import { normalizeUsageSettings } from '../shared/usage'
import { mergeAppearance, normalizeAppearance, validateAppearance } from '../shared/appearance'
import { normalizeLegacyClaudeArgs } from './sessions/legacyClaudeArgs'

/**
 * User settings in `userData/settings.json`, created with the defaults on first read. Changes are applied one at a
 * time and written to a temp file that is renamed over it, so a crash cannot leave half a file.
 */
export class SettingsStore {
  private readonly filePath: string
  private cache: Settings | null = null
  private loadPromise: Promise<Settings> | null = null
  private mutationTail: Promise<void> = Promise.resolve()
  private persistSeq = 0
  private readonly listeners = new Set<(settings: Settings) => void>()

  constructor(filePath: string = join(app.getPath('userData'), 'settings.json')) {
    this.filePath = filePath
  }

  async get(): Promise<Settings> {
    if (this.cache) return this.clone(this.cache)
    this.loadPromise ??= this.load().then(
      (loaded) => {
        this.cache = loaded
        return loaded
      },
      (error: unknown) => {
        // A failed read must stay retryable instead of failing every later get().
        this.loadPromise = null
        throw error
      }
    )
    return this.clone(await this.loadPromise)
  }

  async set(patch: SettingsPatch): Promise<Settings> {
    const mutation = this.mutationTail.then(async () => {
      const current = this.cache ? this.clone(this.cache) : await this.get()
      // Built field by field, so a load-time agentLaunchIssue is dropped: the
      // persisted valid agentLaunch replaces the malformed stored value.
      let next: Settings = {
      settingsRevision: current.settingsRevision + 1,
      cfabDirOverride:
        patch.cfabDirOverride !== undefined
          ? patch.cfabDirOverride
          : current.cfabDirOverride,
      notificationPolicy: {
        ...current.notificationPolicy,
        ...patch.notificationPolicy
      },
      notificationDefaults: current.notificationDefaults,
      notificationNotice: patch.notificationNotice === false ? false : current.notificationNotice,
      waitingDetectionThresholds: {
        ...current.waitingDetectionThresholds,
        ...patch.waitingDetectionThresholds
      },
      scrollbackRingSize:
        patch.scrollbackRingSize !== undefined
          ? patch.scrollbackRingSize
          : current.scrollbackRingSize,
      claudeArgs: patch.claudeArgs !== undefined ? patch.claudeArgs : current.claudeArgs,
      defaultCwd: patch.defaultCwd !== undefined ? patch.defaultCwd : current.defaultCwd,
      agentLaunch: mergeAgentLaunchSettings(current.agentLaunch, patch.agentLaunch),
      claudeArgsMigration:
        current.claudeArgsMigration.status === 'pendingPersistence'
          ? { ...current.claudeArgsMigration, status: 'migrated' }
          : current.claudeArgsMigration,
      appearance: mergeAppearance(current.appearance, patch.appearance),
      usage: normalizeUsageSettings({ ...current.usage, ...patch.usage })
      }
      if (patch.claudeArgs !== undefined) next = this.applyClaudeArgsNormalization(next, patch)
      this.validate(next)
      await this.persist(next)
      this.cache = next
      const snapshot = this.clone(next)
      for (const listener of this.listeners) {
        try {
          listener(snapshot)
        } catch {
          // The change is already on disk, so a failing listener must not report it as failed.
        }
      }
      return snapshot
    })
    // A rejected write must not poison later mutations.
    this.mutationTail = mutation.then(() => undefined, () => undefined)
    return mutation
  }

  onChanged(listener: (settings: Settings) => void): () => void {
    this.listeners.add(listener)
    return () => this.listeners.delete(listener)
  }

  private async load(): Promise<Settings> {
    try {
      const raw = await readFile(this.filePath, 'utf-8')
      const parsed = JSON.parse(raw) as Partial<Settings>
      let loaded: Settings = {
        settingsRevision:
          typeof parsed.settingsRevision === 'number' && Number.isSafeInteger(parsed.settingsRevision)
            ? Math.max(0, parsed.settingsRevision)
            : 0,
        cfabDirOverride:
          parsed.cfabDirOverride === null || typeof parsed.cfabDirOverride === 'string'
            ? parsed.cfabDirOverride
            : DEFAULT_SETTINGS.cfabDirOverride,
        ...this.loadNotifications(parsed),
        waitingDetectionThresholds: {
          idleMs:
            typeof parsed.waitingDetectionThresholds?.idleMs === 'number' &&
            parsed.waitingDetectionThresholds.idleMs >= 0
              ? parsed.waitingDetectionThresholds.idleMs
              : DEFAULT_SETTINGS.waitingDetectionThresholds.idleMs,
          notifyAfterMs:
            typeof parsed.waitingDetectionThresholds?.notifyAfterMs === 'number' &&
            parsed.waitingDetectionThresholds.notifyAfterMs >= 0
              ? parsed.waitingDetectionThresholds.notifyAfterMs
              : DEFAULT_SETTINGS.waitingDetectionThresholds.notifyAfterMs,
          promptPatterns: Array.isArray(parsed.waitingDetectionThresholds?.promptPatterns)
            ? parsed.waitingDetectionThresholds.promptPatterns.filter(
                (pattern): pattern is string => typeof pattern === 'string'
              )
            : [...DEFAULT_SETTINGS.waitingDetectionThresholds.promptPatterns]
        },
        scrollbackRingSize:
          typeof parsed.scrollbackRingSize === 'number' && parsed.scrollbackRingSize >= 0
            ? parsed.scrollbackRingSize
            : DEFAULT_SETTINGS.scrollbackRingSize,
        claudeArgs: typeof parsed.claudeArgs === 'string' ? parsed.claudeArgs : DEFAULT_SETTINGS.claudeArgs,
        defaultCwd:
          parsed.defaultCwd === null || typeof parsed.defaultCwd === 'string'
            ? parsed.defaultCwd
            : DEFAULT_SETTINGS.defaultCwd,
        ...this.loadAgentLaunch(parsed.agentLaunch),
        claudeArgsMigration: this.normalizeMigration(parsed.claudeArgsMigration),
        appearance: normalizeAppearance(parsed.appearance),
        usage: normalizeUsageSettings(parsed.usage)
      }
      if (parsed.notificationDefaults !== DEFAULT_SETTINGS.notificationDefaults && !loaded.agentLaunchIssue) {
        // What is not written is changed again at the next start, and the next save writes it.
        await this.persist({ ...parsed, ...this.loadNotifications(parsed) }).catch(() => undefined)
      }
      if (parsed.agentLaunch === undefined && loaded.claudeArgs) {
        const migrated = {
          ...this.applyClaudeArgsNormalization(loaded, {}),
          settingsRevision: loaded.settingsRevision + 1
        }
        if (migrated !== loaded) {
          try {
            await this.persist(migrated)
            loaded = migrated
          } catch {
            loaded = {
              ...migrated,
              claudeArgsMigration: { ...migrated.claudeArgsMigration, status: 'pendingPersistence' }
            }
          }
        }
      }
      return loaded
    } catch (err) {
      if ((err as NodeJS.ErrnoException).code === 'ENOENT') {
        await this.persist(DEFAULT_SETTINGS)
        return DEFAULT_SETTINGS
      }
      throw err
    }
  }

  /** Whoever had kept the old default is moved to the new one once, and told so. */
  private loadNotifications(parsed: Partial<Settings>): Pick<Settings, 'notificationPolicy' | 'notificationDefaults' | 'notificationNotice'> {
    const { notificationDefaults } = DEFAULT_SETTINGS
    const stored = parsed.notificationPolicy?.mode
    const mode = stored === 'all' || stored === 'waitingOnly' || stored === 'none' ? stored : DEFAULT_SETTINGS.notificationPolicy.mode
    const isOld = parsed.notificationDefaults !== notificationDefaults
    const isMoved = isOld && mode === 'waitingOnly'
    return {
      notificationPolicy: { mode: isMoved ? 'all' : mode },
      notificationDefaults,
      notificationNotice: isMoved || parsed.notificationNotice === true
    }
  }

  private clone(settings: Settings): Settings {
    return {
      ...settings,
      notificationPolicy: { ...settings.notificationPolicy },
      waitingDetectionThresholds: {
        ...settings.waitingDetectionThresholds,
        promptPatterns: [...settings.waitingDetectionThresholds.promptPatterns]
      },
      agentLaunch: cloneAgentLaunchSettings(settings.agentLaunch),
      claudeArgsMigration: {
        ...settings.claudeArgsMigration,
        reasonCodes: settings.claudeArgsMigration.reasonCodes
          ? [...settings.claudeArgsMigration.reasonCodes]
          : undefined
      },
      appearance: { ...settings.appearance },
      usage: { ...settings.usage, hidden: [...settings.usage.hidden] }
    }
  }

  private validate(settings: Settings): void {
    if (!Number.isFinite(settings.scrollbackRingSize) || settings.scrollbackRingSize < 0) {
      throw new Error('settings.scrollbackRingSize must be a non-negative number')
    }
    if (!Number.isFinite(settings.waitingDetectionThresholds.idleMs) || settings.waitingDetectionThresholds.idleMs < 0) {
      throw new Error('settings.waitingDetectionThresholds.idleMs must be a non-negative number')
    }
    if (
      !Number.isFinite(settings.waitingDetectionThresholds.notifyAfterMs) ||
      settings.waitingDetectionThresholds.notifyAfterMs < 0
    ) {
      throw new Error('settings.waitingDetectionThresholds.notifyAfterMs must be a non-negative number')
    }
    if (typeof settings.claudeArgs !== 'string' || Buffer.byteLength(settings.claudeArgs, 'utf8') > 65_536) {
      throw new Error('settings.claudeArgs must be at most 64 KiB')
    }
    validateAppearance(settings.appearance)
  }

  /**
   * A malformed stored value must not make every settings read (and so every
   * terminal spawn) fail. Defaults are used in memory, the file is left as is,
   * and the field error is surfaced until the next successful save replaces it.
   */
  private loadAgentLaunch(value: unknown): Pick<Settings, 'agentLaunch' | 'agentLaunchIssue'> {
    try {
      return { agentLaunch: normalizeAgentLaunchSettings(value) }
    } catch (error) {
      return {
        agentLaunch: normalizeAgentLaunchSettings(undefined),
        agentLaunchIssue: error instanceof Error ? error.message : String(error)
      }
    }
  }

  private normalizeMigration(value: unknown): Settings['claudeArgsMigration'] {
    if (!value || typeof value !== 'object') return { version: 1, status: 'notRequired', originalRaw: '' }
    const parsed = value as Partial<Settings['claudeArgsMigration']>
    const statuses = new Set(['notRequired', 'migrated', 'blocked', 'pendingPersistence'])
    return {
      version: 1,
      status: typeof parsed.status === 'string' && statuses.has(parsed.status) ? parsed.status as Settings['claudeArgsMigration']['status'] : 'notRequired',
      originalRaw: typeof parsed.originalRaw === 'string' ? parsed.originalRaw : '',
      reasonCodes: Array.isArray(parsed.reasonCodes)
        ? parsed.reasonCodes.filter((item): item is string => typeof item === 'string')
        : undefined
    }
  }

  private applyClaudeArgsNormalization(settings: Settings, patch: SettingsPatch): Settings {
    const originalRaw = settings.claudeArgs
    const normalized = normalizeLegacyClaudeArgs(originalRaw)
    if (!normalized.migrated) {
      if (normalized.reasonCodes.length === 0) {
        return { ...settings, claudeArgsMigration: { version: 1, status: 'notRequired', originalRaw: '' } }
      }
      return {
        ...settings,
        claudeArgsMigration: {
          version: 1,
          status: 'blocked',
          originalRaw,
          reasonCodes: normalized.reasonCodes
        }
      }
    }
    if (normalized.reasonCodes.length > 0) {
      return {
        ...settings,
        claudeArgsMigration: {
          version: 1,
          status: 'blocked',
          originalRaw,
          reasonCodes: normalized.reasonCodes
        }
      }
    }
    const structured = patch.agentLaunch?.defaults?.claude
    if (
      (normalized.model && structured?.model !== undefined) ||
      (normalized.effort && structured?.effort !== undefined)
    ) {
      throw new Error('Claude selector appears in both compatibility arguments and structured launch defaults')
    }
    return {
      ...settings,
      claudeArgs: normalized.cleanedRaw,
      agentLaunch: mergeAgentLaunchSettings(settings.agentLaunch, {
        defaults: {
          claude: {
            ...(normalized.model ? { model: { kind: 'explicit' as const, value: normalized.model } } : {}),
            ...(normalized.effort ? { effort: { kind: 'explicit' as const, value: normalized.effort } } : {})
          }
        }
      }),
      claudeArgsMigration: {
        version: 1,
        status: 'migrated',
        originalRaw
      }
    }
  }

  private async persist(settings: Partial<Settings>): Promise<void> {
    // A tmp path per write, so two writes can never rename each other's file away.
    const seq = this.persistSeq++
    await mkdir(dirname(this.filePath), { recursive: true })
    const tmpPath = `${this.filePath}.${seq}.tmp`
    await writeFile(tmpPath, JSON.stringify(settings, null, 2), 'utf-8')
    await rename(tmpPath, this.filePath)
  }
}

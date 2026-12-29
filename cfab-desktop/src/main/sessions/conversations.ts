// Whether an agent still has a conversation. Only the names of its files are looked at, never what is in them.

import { access, readdir } from 'node:fs/promises'
import { join } from 'node:path'
import type { AgentClient } from '../../shared/agentLaunch'
import { CONVERSATIONS_LISTED_EVERY_MS } from '../../shared/sessionLimits'
import type { Clock } from './held/clock'
import { homeOf, type Account } from './held/places'

export interface ConversationsDeps {
  account: Account
  clock: Clock
  /** The names in a folder. */
  list?: (folder: string) => Promise<string[]>
}

/** The names of the files, or null where nobody can say. */
type Listing = Set<string> | null

export class Conversations {
  private readonly deps: Required<ConversationsDeps>
  private readonly listed = new Map<AgentClient, { at: number; names: Promise<Listing> }>()

  constructor(deps: ConversationsDeps) {
    this.deps = { list: (folder) => readdir(folder), ...deps }
  }

  /** Null where it is not known; that must never keep a bot from being reopened. */
  async isThere(client: AgentClient | undefined, id: string | null, isFresh = false): Promise<boolean | null> {
    if (!client || !id) return null
    const names = await this.namesOf(client, isFresh)
    return names && names.has(client === 'claude' ? `${id}.jsonl` : `${id}.db`)
  }

  private namesOf(client: AgentClient, isFresh: boolean): Promise<Listing> {
    const now = this.deps.clock.now()
    const known = this.listed.get(client)
    if (known && !isFresh && now - known.at < CONVERSATIONS_LISTED_EVERY_MS) return known.names
    const names = (client === 'claude' ? this.ofClaude() : this.ofAgy()).catch(() => null)
    this.listed.set(client, { at: now, names })
    return names
  }

  /** One folder for each project, with the conversations held there. */
  private async ofClaude(): Promise<Listing> {
    const { account, list } = this.deps
    const own = account.env.CLAUDE_CONFIG_DIR || join(homeOf(account), '.claude')
    await access(own)
    const projects = join(own, 'projects')
    const folders = await list(projects).catch(ofMissing)
    const files = await Promise.all(folders.map((folder) => list(join(projects, folder)).catch(ofMissing)))
    return new Set(files.flat())
  }

  private async ofAgy(): Promise<Listing> {
    const own = join(homeOf(this.deps.account), '.gemini/antigravity-cli')
    await access(own)
    return new Set(await this.deps.list(join(own, 'conversations')).catch(ofMissing))
  }
}

/** A missing folder and a file in its place have no conversations; one that cannot be read may have them. */
function ofMissing(error: NodeJS.ErrnoException): string[] {
  if (error.code === 'ENOENT' || error.code === 'ENOTDIR') return []
  throw error
}

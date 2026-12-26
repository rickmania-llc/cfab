import { createHash, randomUUID } from 'node:crypto'
import { access, realpath } from 'node:fs/promises'
import { constants } from 'node:fs'
import { delimiter, join } from 'node:path'
import { spawn } from 'node:child_process'
import type { AgentCapabilityResponse, AgentClient, AgentClientAvailability, AgentModelCapability } from '../../shared/agentLaunch'
import { CapabilityCache } from './capabilityCache'
import { parseAgyCapabilities } from './agyCapabilities'
import { parseClaudeCapabilities } from './claudeCapabilities'
import { parseCodexCapabilityPages } from './codexCapabilities'

export interface AgentCapabilityRecord {
  capabilityRef: string
  scopeKey: string
  client: AgentClient
  executablePath: string
  version: string
  contextGeneration: string
  discoveredAt: number
  source: 'claude-local-model' | 'codex-app-server' | 'agy-cli-models'
  models: AgentModelCapability[]
  defaultModel?: string
  providerClass?: string
  status: 'available'
}

export type AgentCapabilities = Omit<AgentCapabilityRecord, 'status'> & AgentCapabilityResponse

export interface CapabilityDiscoveryInput {
  client: AgentClient
  cwd: string
  contextGeneration: string
  claudeArgs?: string[]
  refresh?: boolean
  signal?: AbortSignal
}

export interface AgentCapabilityServiceDeps {
  cache: CapabilityCache
  now?: () => number
  env?: NodeJS.ProcessEnv
  runCommand?: typeof runBoundedCommand
  runModelList?: typeof runCodexModelList
  discoveryTimeoutMs?: number
}

interface InFlightProbe {
  promise: Promise<AgentCapabilities>
  controller: AbortController
  consumers: number
}

export class AgentCapabilityService {
  private readonly deps: AgentCapabilityServiceDeps
  private readonly inFlight = new Map<string, InFlightProbe>()
  private readonly now: () => number
  private readonly env: NodeJS.ProcessEnv
  private readonly runCommand: typeof runBoundedCommand
  private readonly runModelList: typeof runCodexModelList
  private readonly discoveryTimeoutMs: number

  constructor(deps: AgentCapabilityServiceDeps) {
    this.deps = deps
    this.now = deps.now ?? Date.now
    this.env = deps.env ?? process.env
    this.runCommand = deps.runCommand ?? runBoundedCommand
    this.runModelList = deps.runModelList ?? runCodexModelList
    this.discoveryTimeoutMs = deps.discoveryTimeoutMs ?? 5_000
  }

  async availability(client: AgentClient, cwd: string, signal?: AbortSignal): Promise<AgentClientAvailability> {
    try {
      const executablePath = await resolveExecutable(client, this.env, signal)
      const versionOutput = await this.runCommand(executablePath, ['--version'], cwd, this.env, signal)
      return { available: true, executablePath, version: exactVersion(versionOutput.stdout) }
    } catch (error) {
      return { available: false, reason: error instanceof Error ? error.message : String(error) }
    }
  }

  async discover(input: CapabilityDiscoveryInput): Promise<AgentCapabilities> {
    // One deadline covers resolution, version discovery, and the client
    // adapter. Individual subprocess bounds remain defense in depth.
    const deadlineSignal = AbortSignal.timeout(this.discoveryTimeoutMs)
    const signal = input.signal ? AbortSignal.any([input.signal, deadlineSignal]) : deadlineSignal
    const executablePath = await resolveExecutable(input.client, this.env, signal)
    const versionOutput = await this.runCommand(executablePath, ['--version'], input.cwd, this.env, signal)
    const version = exactVersion(versionOutput.stdout)
    // Evidence is reused across launch directories and settings saves until
    // the user refreshes or the executable, version, or Claude extras change.
    const scopeKey = createHash('sha256').update(JSON.stringify({
      client: input.client,
      executablePath,
      version,
      contextGeneration: input.contextGeneration,
      claudeArgs: input.client === 'claude' ? input.claudeArgs ?? [] : []
    })).digest('hex')
    if (!input.refresh) {
      const cached = await waitForSignal(this.deps.cache.get(scopeKey), signal)
      if (cached) return this.project(cached)
    }
    const existing = this.inFlight.get(scopeKey)
    if (existing && !existing.controller.signal.aborted) return this.joinProbe(existing, signal)
    const controller = new AbortController()
    const sharedSignal = AbortSignal.any([deadlineSignal, controller.signal])
    const promise = this.probe({ ...input, signal: sharedSignal, executablePath, version, scopeKey })
      .finally(() => {
        if (this.inFlight.get(scopeKey)?.controller === controller) this.inFlight.delete(scopeKey)
      })
    const record: InFlightProbe = {
      controller,
      consumers: 0,
      promise
    }
    this.inFlight.set(scopeKey, record)
    return this.joinProbe(record, signal)
  }

  private async joinProbe(record: InFlightProbe, signal: AbortSignal): Promise<AgentCapabilities> {
    record.consumers += 1
    try {
      return await waitForSignal(record.promise, signal)
    } finally {
      record.consumers -= 1
      if (record.consumers === 0) record.controller.abort()
    }
  }

  private async probe(
    input: CapabilityDiscoveryInput & { executablePath: string; version: string; scopeKey: string }
  ): Promise<AgentCapabilities> {
    let parsed
    let source: AgentCapabilityRecord['source']
    if (input.client === 'claude') {
      const [modelResponse, helpResponse] = await Promise.all([
        this.runCommand(
          input.executablePath,
          [...(input.claudeArgs ?? []), '-p', '--output-format', 'json', '/model'],
          input.cwd,
          this.env,
          input.signal
        ),
        this.runCommand(input.executablePath, ['--help'], input.cwd, this.env, input.signal)
      ])
      parsed = parseClaudeCapabilities(modelResponse.stdout, helpResponse.stdout)
      source = 'claude-local-model'
    } else if (input.client === 'agy') {
      const [modelResponse, helpResponse] = await Promise.all([
        this.runCommand(input.executablePath, ['models'], input.cwd, this.env, input.signal),
        this.runCommand(input.executablePath, ['--help'], input.cwd, this.env, input.signal)
      ])
      parsed = parseAgyCapabilities(modelResponse.stdout, helpResponse.stdout || helpResponse.stderr)
      source = 'agy-cli-models'
    } else {
      const pages = await this.runModelList(
        input.executablePath,
        input.cwd,
        this.env,
        input.signal
      )
      parsed = parseCodexCapabilityPages(pages)
      source = 'codex-app-server'
    }
    const record: AgentCapabilityRecord = {
      capabilityRef: randomUUID(),
      scopeKey: input.scopeKey,
      client: input.client,
      executablePath: input.executablePath,
      version: input.version,
      contextGeneration: input.contextGeneration,
      discoveredAt: this.now(),
      source,
      status: 'available',
      ...parsed
    }
    try {
      await this.deps.cache.put(record)
    } catch {
      // Current complete evidence remains usable when the optional cache cannot persist.
    }
    return this.project(record)
  }

  private project(record: AgentCapabilityRecord): AgentCapabilities {
    const limitations = record.source === 'claude-local-model'
      ? ['Claude lists model aliases and one effort set for all models; a model may reject or clamp an effort.']
      : record.source === 'agy-cli-models'
        ? ['Antigravity lists model variants and one effort set for all models; some model IDs already encode an effort level.']
        : []
    return {
      ...structuredClone(record),
      ageMs: Math.max(0, this.now() - record.discoveredAt),
      limitations
    }
  }
}

async function runCodexModelList(
  executable: string,
  cwd: string,
  env: NodeJS.ProcessEnv,
  signal?: AbortSignal
): Promise<unknown[]> {
  if (signal?.aborted) throw new Error('Capability probe cancelled')
  return new Promise((resolve, reject) => {
    const child = spawn(executable, ['app-server'], { cwd, env, shell: false, stdio: ['pipe', 'pipe', 'pipe'] })
    const pages: unknown[] = []
    let lineBuffer = ''
    let bytes = 0
    let requestId = 2
    let settled = false
    const send = (message: unknown): void => {
      child.stdin.write(`${JSON.stringify(message)}\n`)
    }
    const finish = (error?: Error): void => {
      if (settled) return
      settled = true
      clearTimeout(timer)
      signal?.removeEventListener('abort', abort)
      child.kill('SIGKILL')
      if (error) reject(error)
      else resolve(pages)
    }
    const handleLine = (line: string): void => {
      if (!line.trim()) return
      let message: Record<string, unknown>
      try {
        message = JSON.parse(line) as Record<string, unknown>
      } catch {
        finish(new Error('Codex app-server returned malformed JSON'))
        return
      }
      if (message.id === 1) {
        if (message.error) return finish(new Error('Codex app-server initialize failed'))
        send({ method: 'initialized', params: {} })
        send({ id: requestId, method: 'model/list', params: { includeHidden: false } })
        return
      }
      if (message.id !== requestId) return
      if (message.error || !message.result || typeof message.result !== 'object') {
        finish(new Error('Codex model/list failed'))
        return
      }
      pages.push(message.result)
      const page = message.result as Record<string, unknown>
      const cursor = page.nextCursor ?? page.next_cursor ?? null
      if (cursor === null) return finish()
      if (typeof cursor !== 'string' || pages.length >= 5) {
        finish(new Error('Codex model/list exceeded the pagination bound'))
        return
      }
      requestId += 1
      send({ id: requestId, method: 'model/list', params: { includeHidden: false, cursor } })
    }
    child.stdout.on('data', (chunk: Buffer) => {
      bytes += chunk.byteLength
      if (bytes > 524_288) return finish(new Error('Codex app-server output exceeded 512 KiB'))
      lineBuffer += chunk.toString('utf8')
      let newline = lineBuffer.indexOf('\n')
      while (newline >= 0) {
        const line = lineBuffer.slice(0, newline)
        lineBuffer = lineBuffer.slice(newline + 1)
        handleLine(line)
        newline = lineBuffer.indexOf('\n')
      }
    })
    child.stderr.on('data', (chunk: Buffer) => {
      bytes += chunk.byteLength
      if (bytes > 524_288) finish(new Error('Codex app-server output exceeded 512 KiB'))
    })
    child.once('error', (error) => finish(error))
    child.once('exit', (code) => {
      if (!settled) finish(new Error(`Codex app-server exited ${code ?? 'unknown'} before model/list completed`))
    })
    const abort = (): void => finish(new Error('Capability probe cancelled'))
    const timer = setTimeout(() => finish(new Error('Capability discovery timed out after 5 seconds')), 5_000)
    if (signal?.aborted) abort()
    else signal?.addEventListener('abort', abort, { once: true })
    if (!settled) send({ id: 1, method: 'initialize', params: { clientInfo: { name: 'cfab-desktop', version: '1' } } })
  })
}

function exactVersion(output: string): string {
  const match = output.match(/\b\d+\.\d+\.\d+\b/)
  if (!match) throw new Error('Client did not report an exact semantic version')
  return match[0]
}

async function resolveExecutable(client: AgentClient, env: NodeJS.ProcessEnv, signal?: AbortSignal): Promise<string> {
  const pathEntries = (env.PATH ?? '').split(delimiter).filter(Boolean)
  const extensions = process.platform === 'win32' ? (env.PATHEXT ?? '.EXE;.CMD;.BAT').split(';') : ['']
  const candidates = pathEntries.flatMap((entry) => extensions.map((extension) => join(entry, `${client}${extension}`)))
  const resolutionSignal = signal
    ? AbortSignal.any([signal, AbortSignal.timeout(2_000)])
    : AbortSignal.timeout(2_000)
  for (const candidate of candidates) {
    try {
      await waitForSignal(access(candidate, constants.X_OK), resolutionSignal)
      return await waitForSignal(realpath(candidate), resolutionSignal)
    } catch {
      if (resolutionSignal.aborted) throw new Error(`${client} executable resolution timed out or was cancelled`)
      // Continue through the explicit PATH candidates without invoking a shell.
    }
  }
  throw new Error(`${client} executable is unavailable`)
}

export async function runBoundedCommand(
  executable: string,
  argv: string[],
  cwd: string,
  env: NodeJS.ProcessEnv,
  signal?: AbortSignal,
  stdin?: string
): Promise<{ stdout: string; stderr: string }> {
  if (signal?.aborted) throw new Error('Capability probe cancelled')
  return new Promise((resolve, reject) => {
    const child = spawn(executable, argv, { cwd, env, shell: false, stdio: ['pipe', 'pipe', 'pipe'] })
    const chunks: Buffer[] = []
    const errors: Buffer[] = []
    let bytes = 0
    let settled = false
    const finish = (error?: Error): void => {
      if (settled) return
      settled = true
      clearTimeout(timer)
      signal?.removeEventListener('abort', abort)
      if (error) reject(error)
      else resolve({ stdout: Buffer.concat(chunks).toString('utf8'), stderr: Buffer.concat(errors).toString('utf8') })
    }
    const capture = (target: Buffer[]) => (chunk: Buffer): void => {
      bytes += chunk.byteLength
      if (bytes > 524_288) {
        child.kill('SIGKILL')
        finish(new Error('Capability probe output exceeded 512 KiB'))
      } else target.push(chunk)
    }
    child.stdout.on('data', capture(chunks))
    child.stderr.on('data', capture(errors))
    child.once('error', (error) => finish(error))
    child.once('exit', (code) => finish(code === 0 ? undefined : new Error(`Capability probe exited ${code ?? 'unknown'}`)))
    const abort = (): void => {
      child.kill('SIGKILL')
      finish(new Error('Capability probe cancelled'))
    }
    const timer = setTimeout(() => {
      child.kill('SIGKILL')
      finish(new Error('Capability discovery timed out after 5 seconds'))
    }, 5_000)
    if (signal?.aborted) abort()
    else signal?.addEventListener('abort', abort, { once: true })
    if (!settled) {
      if (stdin !== undefined) child.stdin.end(stdin)
      else child.stdin.end()
    }
  })
}

function waitForSignal<T>(operation: Promise<T>, signal?: AbortSignal): Promise<T> {
  if (!signal) return operation
  if (signal.aborted) return Promise.reject(new Error('Capability discovery cancelled or timed out'))
  return new Promise<T>((resolve, reject) => {
    const abort = (): void => reject(new Error('Capability discovery cancelled or timed out'))
    signal.addEventListener('abort', abort, { once: true })
    operation.then(
      (value) => {
        signal.removeEventListener('abort', abort)
        resolve(value)
      },
      (error: unknown) => {
        signal.removeEventListener('abort', abort)
        reject(error)
      }
    )
  })
}

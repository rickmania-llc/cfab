import type { AgentChoices, AgentClient, InitialIntent, LaunchChoice } from '../../shared/agentLaunch'
import { renderInitialPrompt } from '../../shared/agentLaunch'
import { realpath, stat } from 'node:fs/promises'
import { homedir } from 'node:os'
import { normalizeLegacyClaudeArgs } from './legacyClaudeArgs'

const MODEL_MAX = 256
const EFFORT_MAX = 64

export interface ReviewedCwd {
  path: string
  device: number
  inode: number
}

export async function prepareReviewedCwd(explicitCwd: string | undefined, defaultCwd: string | null): Promise<ReviewedCwd> {
  const requested = explicitCwd?.trim() || defaultCwd?.trim() || homedir()
  const expanded = requested === '~' ? homedir() : requested.replace(/^~(?=[/\\])/, homedir())
  let resolved: string
  try {
    resolved = await realpath(expanded)
  } catch {
    throw new Error(`Launch directory is unavailable: ${expanded}`)
  }
  const details = await stat(resolved)
  if (!details.isDirectory()) throw new Error(`Launch path is not a directory: ${resolved}`)
  return { path: resolved, device: details.dev, inode: details.ino }
}

export async function revalidateReviewedCwd(reviewed: ReviewedCwd): Promise<void> {
  let resolved: string
  try {
    resolved = await realpath(reviewed.path)
  } catch {
    throw new Error('The reviewed launch directory is no longer available')
  }
  const details = await stat(resolved)
  if (!details.isDirectory() || resolved !== reviewed.path || details.dev !== reviewed.device || details.ino !== reviewed.inode) {
    throw new Error('The reviewed launch directory changed; review the launch again')
  }
}

export interface AgentLaunchCommand {
  executable: AgentClient
  argv: string[]
  prompt?: string
}

function validateChoice(choice: LaunchChoice, field: 'model' | 'effort'): string | undefined {
  if (choice.kind === 'cliDefault') return undefined
  const max = field === 'model' ? MODEL_MAX : EFFORT_MAX
  if (choice.value.includes('\0') || Buffer.byteLength(choice.value, 'utf8') > max || choice.value.length === 0) {
    throw new Error(`Invalid ${field} choice`)
  }
  if (field === 'effort' && !/^[A-Za-z0-9._-]+$/.test(choice.value)) {
    throw new Error('Effort contains unsupported characters')
  }
  return choice.value
}

export function buildAgentLaunchCommand(options: {
  client: AgentClient
  choices: AgentChoices
  intent: InitialIntent
  claudeArgs?: string
  allowLeadingHyphenOperand?: boolean
}): AgentLaunchCommand {
  const model = validateChoice(options.choices.model, 'model')
  const effort = validateChoice(options.choices.effort, 'effort')
  const prompt = renderInitialPrompt(options.client, options.intent)
  const argv: string[] = []
  let extrasEndOpen = false

  if (options.client === 'claude' && options.claudeArgs) {
    const normalized = normalizeLegacyClaudeArgs(options.claudeArgs)
    if (normalized.reasonCodes.length > 0) {
      throw new Error(`Unsupported Claude compatibility arguments: ${normalized.reasonCodes.join(', ')}`)
    }
    argv.push(...normalized.argv)
    extrasEndOpen = normalized.endsWithOpenOption
  }
  if (model) argv.push('--model', model)
  if (effort) {
    if (options.client === 'claude' || options.client === 'agy') argv.push('--effort', effort)
    else argv.push('--config', `model_reasoning_effort="${effort}"`)
  }
  if (prompt !== undefined) {
    if (options.client === 'agy') {
      argv.push('-i', prompt)
    } else {
      // A trailing multi/optional-value extra such as `--add-dir DIR` would
      // otherwise consume the prompt as one of its values.
      const promptWouldBeConsumed = extrasEndOpen && !model && !effort
      if (prompt.startsWith('-') || promptWouldBeConsumed) {
        if (!options.allowLeadingHyphenOperand) {
          throw new Error(prompt.startsWith('-')
            ? 'This client has no verified leading-hyphen prompt boundary'
            : 'Claude arguments end with a multi-value option such as --add-dir, and this Claude version has no verified prompt boundary; move that option earlier')
        }
        argv.push('--')
      }
      argv.push(prompt)
    }
  }
  return { executable: options.client, argv, prompt }
}

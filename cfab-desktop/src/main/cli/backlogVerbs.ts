// The writes of `cfab backlog`: what a user or a list wrote goes to the standard input, and only names and choices are
// arguments, behind `--` where they stand alone.

import { stat, readFile } from 'node:fs/promises'
import type { BacklogListSource, CliMutateArgsMap, CliResult } from '../../shared/types/cli'

type BacklogVerbs = { [Verb in keyof CliMutateArgsMap as Verb extends `backlog${string}` ? Verb : never]: CliMutateArgsMap[Verb] }
export type BacklogVerb = keyof BacklogVerbs

/** The CLI's own limit. */
const LARGEST_LIST = 1024 * 1024

interface Call {
  words: readonly string[]
  stdin?: string | Uint8Array
}

const textOption = (name: string, text: string | undefined): string[] => (text ? [`--${name}-file`, '-'] : [])
const flags = (...given: [boolean | undefined, string][]): string[] => given.flatMap(([isGiven, name]) => (isGiven ? [name] : []))
const valued = (name: string, value: string | number | undefined): string[] => (value === undefined || value === '' ? [] : [`--${name}`, String(value)])

const inputOf = (list: BacklogListSource): string | Uint8Array => {
  if ('text' in list) return list.text
  if ('bytes' in list) return list.bytes
  throw new Error('a chosen file has to be read first')
}

const CALLS: { [Verb in BacklogVerb]: (args: BacklogVerbs[Verb]) => Call } = {
  backlogAdd: ({ project, item, asNew }) => ({
    words: ['add', '--items-file', '-', ...flags([asNew, '--as-new']), '--', project], stdin: JSON.stringify([item])
  }),
  backlogChange: ({ item, type, impact, title, description, notSameAs }) => ({
    words: [
      'change', ...valued('type', type), ...valued('impact', impact), ...valued('title', title), ...textOption('description', description),
      ...(notSameAs ?? []).flatMap((name) => valued('not-same-as', name)), '--', item
    ],
    stdin: description
  }),
  backlogDismiss: ({ items, reason }) => ({ words: ['dismiss', '--reason-file', '-', '--', ...items], stdin: reason }),
  backlogClose: ({ items, commit, note }) => ({ words: ['close', ...valued('commit', commit), ...textOption('note', note), '--', ...items], stdin: note }),
  backlogReopen: ({ items, note }) => ({ words: ['reopen', ...textOption('note', note), '--', ...items], stdin: note }),
  backlogMerge: ({ item, into }) => ({ words: ['merge', '--into', into, '--', item] }),
  backlogUnmerge: ({ item }) => ({ words: ['unmerge', '--', item] }),
  backlogMarkdown: ({ project, items, out, withVulnerabilities }) => ({
    words: ['markdown', '--out', out, '--force', '--items', items.join(','), ...flags([withVulnerabilities, '--with-vulnerabilities']), '--', project]
  }),
  backlogCompare: ({ project, from, name, list, asFree }) => ({
    words: ['compare', '--by', 'desktop', '--from', from, ...valued('name', name), '--list-file', '-', ...flags([asFree, '--as-free']), '--', project],
    stdin: inputOf(list)
  }),
  backlogGather: ({ project, replace }) => ({ words: ['gather', '--propose', '--by', 'desktop', ...flags([replace, '--replace']), '--', project] }),
  backlogDecide: ({ project, proposal, revision, decisions }) => ({
    words: ['decide', '--input', '-', '--revision', String(revision), '--', project, proposal], stdin: JSON.stringify({ decisions })
  }),
  backlogAccept: ({ project, proposal, revision, entries, preview }) => ({
    words: ['accept', '--revision', String(revision), ...valued('entries', entries?.join(',')), ...flags([preview, '--preview']), '--', project, proposal]
  }),
  backlogDiscard: ({ project, proposal }) => ({ words: ['discard', '--', project, proposal] }),
  backlogAnswer: ({ project, proposal, out }) => ({ words: ['answer', '--out', out, '--force', '--', project, proposal] })
}

export function isBacklogVerb(verb: string): verb is BacklogVerb {
  return Object.hasOwn(CALLS, verb)
}

export function backlogCall(verb: BacklogVerb, args: unknown): Call {
  const { words, stdin } = (CALLS[verb] as (given: unknown) => Call)(args)
  return { words: ['backlog', ...words], stdin }
}

/** Takes a chosen file's place with its bytes, or says why not. A file that is too large is never read. */
export async function withChosenFile(args: BacklogVerbs['backlogCompare']): Promise<BacklogVerbs['backlogCompare'] | CliResult> {
  if (!('path' in args.list)) return args
  const refused = (reason: string, message: string): CliResult =>
    ({ ok: false, verb: 'backlog compare', code: 'VALIDATION_ERROR', message, details: { reason } })
  try {
    const found = await stat(args.list.path)
    if (!found.isFile()) return refused('bad_input', 'This is no file.')
    if (found.size > LARGEST_LIST) return refused('too_large', `The list is larger than ${LARGEST_LIST} bytes`)
    return { ...args, list: { bytes: await readFile(args.list.path) } }
  } catch (error) {
    return refused('bad_input', `The file could not be read: ${error instanceof Error ? error.message : String(error)}`)
  }
}

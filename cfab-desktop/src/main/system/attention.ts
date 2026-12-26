// What About and the launch notice call out, as plain sentences. Pure, and imports nothing from Electron.

import type { Prerequisite, PrerequisiteName, SetupPhase } from '../../shared/types/system'

export interface AttentionInput {
  phase: SetupPhase
  record: { origin: string | null } | null
  prerequisites: Record<PrerequisiteName, Prerequisite>
}

const PHASE_SENTENCES: Partial<Record<SetupPhase, string>> = {
  never_set_up: 'CFAB is not set up for this account yet.',
  held: 'Setting up CFAB is on hold while factory runs are in flight.',
  failed: 'The last attempt to set up CFAB for this account failed.',
  blocked: 'CFAB cannot be set up on this store as it is.',
  unknown: 'The app could not check whether CFAB is set up for this account.'
}

/** One sentence per problem; a checkout deployment's drift and one missing agent client are not problems. */
export function computeAttention(input: AttentionInput): string[] {
  const sentences: string[] = []
  const phaseSentence = PHASE_SENTENCES[input.phase]
  if (phaseSentence) sentences.push(phaseSentence)
  if (input.phase === 'drifted' && input.record?.origin === 'package') {
    sentences.push('Files CFAB deployed for this account differ from this version; Repair brings them back.')
  }
  const { claude, codex, agy, git, python3 } = input.prerequisites
  if (!git.present) sentences.push('git is missing: code views, diffs and factory runs need it.')
  if (!python3.present) sentences.push('python3 is missing: factory run bookkeeping needs it.')
  if (!claude.present && !codex.present && !agy.present) {
    sentences.push('None of Claude Code, Codex, or Antigravity is installed: agent sessions cannot start.')
  }
  return sentences
}

// What the verbs in a bot's record say about its work, in words.

/** The verbs that say what a bot did. A resumed run is noted as `run`. */
export const DID: Readonly<Record<string, string>> = {
  'create-feature': 'Wrote the FRD',
  'refine-frd': 'Wrote the FRD',
  'create-rd': 'Wrote the RD',
  'refine-rd': 'Wrote the RD',
  'create-plan': 'Wrote the plan',
  'refine-plan': 'Wrote the plan',
  run: 'Built it',
  'record-factory-run': 'Built it',
  'record-sign-off': 'Reviewed it',
  'mark-hand-off-handled': "Handled the review's follow-up",
  'create-quest': 'Researched',
  'refine-quest': 'Researched',
  'complete-shard': 'Researched',
  'complete-quest': 'Researched',
  synthesize: 'Researched',
  'refine-grail': 'Researched',
  'system add': 'Updated systems',
  'system delete': 'Updated systems',
  'system refine': 'Updated systems',
  'system sync': 'Updated systems',
  'integration add': 'Updated integrations',
  'integration delete': 'Updated integrations',
  'integration refine': 'Updated integrations',
  'integration sync': 'Updated integrations',
  'index update-codemap': 'Updated the code map',
  'index refine-codemap': 'Updated the code map',
  'index prune-codemap': 'Updated the code map',
  'index write-node': 'Updated the code map',
  'index finalize': 'Updated the code map',
  'create-roadmap': 'Updated the roadmap',
  'refine-roadmap': 'Updated the roadmap',
  'write-roadmap-doc': 'Updated the roadmap',
  'delete-roadmap-doc': 'Updated the roadmap',
  'append-roadmap-log': 'Updated the roadmap'
}

/** Verbs that a bot uses on the way and that no card names. */
export const WITHOUT_WORDS: readonly string[] = [
  'create-epic', 'refine-epic', 'archive-epic', 'unarchive-epic', 'delete-epic', 'status-set',
  'archive-quest', 'unarchive-quest', 'delete-quest',
  'refine-feature', 'mark-executed', 'archive-feature', 'unarchive-feature', 'delete-feature', 'delete-roadmap',
  'register-project', 'archive-project', 'unarchive-project', 'candidate explore', 'candidate remove', 'testconfig set',
  'index orient', 'index configure', 'index reset', 'index fail', 'run resume', 'run cancel'
]

function wordsOf(verb: string): string | null {
  return Object.hasOwn(DID, verb) ? DID[verb] : null
}

/** What it did last, or nothing. A plan that came with its RD is said together with it. */
export function lastDid(did: readonly string[]): string {
  const last = [...did].reverse().find((verb) => wordsOf(verb) !== null)
  if (last === undefined) return ''
  return last === 'create-plan' && did.includes('create-rd') ? 'Wrote the RD and plan' : (wordsOf(last) ?? '')
}

/** Everything it did, each thing once and in its order. */
export function allDid(did: readonly string[]): string[] {
  return [...new Set(did.flatMap((verb) => wordsOf(verb) ?? []))]
}

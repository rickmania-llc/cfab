// The CLI's rules for the names of a backlog. What passes here can be an argument of a command and a part of a request.

const SAFE_ID = /^[A-Za-z0-9][A-Za-z0-9._-]*$/
const PROPOSAL_ID = /^p-[0-9a-f]{8}$/
const NUMBER = /^[1-9][0-9]*$/

export function isProjectId(value: unknown): value is string {
  return typeof value === 'string' && SAFE_ID.test(value) && !value.includes('..')
}

export function isProposalId(value: unknown): value is string {
  return typeof value === 'string' && PROPOSAL_ID.test(value)
}

/** The project and number of an item's name, split at the last hyphen: a project's own name may end in a number. */
export function itemOf(name: unknown): { project: string; number: number } | null {
  if (typeof name !== 'string') return null
  const at = name.lastIndexOf('-')
  const [project, number] = [name.slice(0, at), name.slice(at + 1)]
  return at > 0 && isProjectId(project) && NUMBER.test(number) ? { project, number: Number(number) } : null
}

export function isItemName(value: unknown): value is string {
  return itemOf(value) !== null
}

// Top-level shape checks a JSON artifact must pass before its structured viewer is used.
import { asObject } from '../../shared/guards'

type Doc = Record<string, unknown>

export function acceptFindings(value: unknown): Doc | null {
  const doc = asObject(value)
  return doc && Array.isArray(doc.items) ? doc : null
}

export function acceptResults(value: unknown): Doc | null {
  const doc = asObject(value)
  return doc && Array.isArray(doc.cases) ? doc : null
}

export function acceptReruns(value: unknown): Doc | null {
  const doc = asObject(value)
  return doc && Array.isArray(doc.reruns) ? doc : null
}

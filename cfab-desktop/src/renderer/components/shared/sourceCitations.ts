import { useEffect, useState } from 'react'

/** A `project-id:path/inside/repo[:line[-line]]` source citation. */
export interface SourceCitation {
  projectId: string
  relPath: string
  line?: number
  endLine?: number
}

export interface CitationMatch {
  citation: SourceCitation
  start: number
  end: number
}

// `rel` may not start with `/`, which keeps `http://…` out; the lookbehind stops a match inside a longer word or path.
const CITATION_RE = /(?<![\w./:-])([A-Za-z0-9][\w.-]*):(?!\/)([^\s:`'"<>()[\]|]+)(?::(\d+)(?:-(\d+))?)?/g

/** Every citation in `text` whose project id is registered; unregistered `word:word` text never matches. */
export function findCitations(text: string, projectIds: ReadonlySet<string>): CitationMatch[] {
  const matches: CitationMatch[] = []
  for (const match of text.matchAll(CITATION_RE)) {
    const [whole, projectId, rawRel, line, endLine] = match
    if (!projectIds.has(projectId)) continue
    let relPath = rawRel
    let end = (match.index ?? 0) + whole.length
    if (line === undefined) {
      // Sentence punctuation after a path belongs to the prose, not the path.
      const trimmed = relPath.replace(/[.,;]+$/, '') || '.'
      end -= relPath.length - trimmed.length
      relPath = trimmed
    }
    matches.push({
      citation: {
        projectId,
        relPath,
        line: line === undefined ? undefined : Number(line),
        endLine: endLine === undefined ? undefined : Number(endLine)
      },
      start: match.index ?? 0,
      end
    })
  }
  return matches
}

/** The citation when `text` is exactly one citation (an inline-code span), else null. */
export function wholeCitation(text: string, projectIds: ReadonlySet<string>): SourceCitation | null {
  const [match] = findCitations(text, projectIds)
  return match && match.start === 0 && match.end === text.length ? match.citation : null
}

// A fragment href survives react-markdown's URL sanitizing; renderLink recognizes the prefix.
export const CITATION_HREF_PREFIX = '#cfab-citation:'

export function toCitationHref(citation: SourceCitation): string {
  return CITATION_HREF_PREFIX + encodeURIComponent(JSON.stringify(citation))
}

export function parseCitationHref(href: string): SourceCitation | null {
  if (!href.startsWith(CITATION_HREF_PREFIX)) return null
  try {
    return JSON.parse(decodeURIComponent(href.slice(CITATION_HREF_PREFIX.length))) as SourceCitation
  } catch {
    return null
  }
}

interface MdNode {
  type: string
  value?: string
  url?: string
  children?: MdNode[]
}

const SKIP_NODE_TYPES = new Set(['link', 'linkReference', 'code', 'inlineCode', 'definition', 'html'])

function splitText(value: string, projectIds: ReadonlySet<string>): MdNode[] {
  const matches = findCitations(value, projectIds)
  if (matches.length === 0) return [{ type: 'text', value }]
  const nodes: MdNode[] = []
  let cursor = 0
  for (const { citation, start, end } of matches) {
    if (start > cursor) nodes.push({ type: 'text', value: value.slice(cursor, start) })
    nodes.push({ type: 'link', url: toCitationHref(citation), children: [{ type: 'text', value: value.slice(start, end) }] })
    cursor = end
  }
  if (cursor < value.length) nodes.push({ type: 'text', value: value.slice(cursor) })
  return nodes
}

function linkCitations(node: MdNode, projectIds: ReadonlySet<string>): void {
  if (!node.children) return
  node.children = node.children.flatMap((child) => {
    if (child.type === 'text' && child.value) return splitText(child.value, projectIds)
    if (!SKIP_NODE_TYPES.has(child.type)) linkCitations(child, projectIds)
    return [child]
  })
}

/** Remark plugin: turns citations in prose text nodes into citation links (inline code is handled at render). */
export function remarkSourceCitations(projectIds: ReadonlySet<string>) {
  return () => (tree: MdNode) => {
    if (projectIds.size > 0) linkCitations(tree, projectIds)
  }
}

// One CLI resolution per project across every open viewer, dropped on each store reload (Locate/roots edits refresh).
const rootCache = new Map<string, Promise<string | null>>()
let cacheInvalidationWired = false

function bridgeAvailable(): boolean {
  return typeof window !== 'undefined' && Boolean(window.cfab)
}

export function resolveCitationRoot(projectId: string): Promise<string | null> {
  if (!cacheInvalidationWired && bridgeAvailable()) {
    cacheInvalidationWired = true
    window.cfab.events.on('store:reloaded', () => rootCache.clear())
  }
  let pending = rootCache.get(projectId)
  if (!pending) {
    pending = window.cfab.store
      .resolveSourceRoot(projectId)
      .then((resolution) => (resolution.exists && resolution.path ? resolution.path : null))
      .catch(() => null)
    rootCache.set(projectId, pending)
  }
  return pending
}

/** Resolved roots for the cited projects: a path, `null` when not found locally, absent while pending. */
export function useCitationRoots(projectIds: readonly string[]): ReadonlyMap<string, string | null> {
  const [roots, setRoots] = useState<ReadonlyMap<string, string | null>>(() => new Map())
  const [reloadToken, setReloadToken] = useState(0)
  const key = [...new Set(projectIds)].sort().join('\n')

  useEffect(() => {
    if (!bridgeAvailable()) return undefined
    return window.cfab.events.on('store:reloaded', () => setReloadToken((token) => token + 1))
  }, [])

  useEffect(() => {
    if (!key || !bridgeAvailable()) return undefined
    let cancelled = false
    const ids = key.split('\n')
    void Promise.all(ids.map(async (id) => [id, await resolveCitationRoot(id)] as const)).then((entries) => {
      if (!cancelled) setRoots(new Map(entries))
    })
    return () => {
      cancelled = true
    }
  }, [key, reloadToken])

  return roots
}

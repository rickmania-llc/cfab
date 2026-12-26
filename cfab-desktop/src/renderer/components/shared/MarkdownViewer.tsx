// MarkdownViewer MOD (RD d8-shared-primitives R5, catalog 3.4) -- the
// single largest piece in this feature, sequenced last because it consumes
// nearly everything built above: the R4 resolver (store-link resolution),
// the R3 EntityChip (chip rendering for resolved links), and D:4's
// `useTopic`/`createTopicSubscription` (the LiveReloadBar's `file:{path}`
// subscription).
//
// Ports `components/knowledge/MarkdownViewer.tsx` (re-implemented, never
// imported), keeping the `ReactMarkdown` + `remarkGfm` + `rehypeHighlight`
// pipeline, the headings/code/tables/monospace rendering, the
// `nodeToText()`/`findCodeChild()` helpers, the external-http-link handling,
// and the ```diff -> `DiffBlock` delegation -- then MODs it with four parts:
//
//   (a) A `path`/`entityRef` prop (today: `{content, className}` only, and
//       cannot know which file it renders) + an optional `onOpenEntity(ref)`
//       prop (the same injected pattern as R3).
//   (b) Store-link resolution: an internal link normalizes against `path`
//       (R4's resolver), then renders as an `EntityChip` whose click invokes
//       `onOpenEntity`. Unresolvable links render inert, never a broken
//       navigation target (this scaffold has no router at all -- handoff D9).
//   (c) A LiveReloadBar riding the open file's `file:{path}` topic (D:4).
//   (d) FULL react-router severance (grail Severance item 4) -- there is no
//       `react-router` import, no `useNavigate`/`useLocation`, and no
//       `QUEST_ARTIFACT_RE`/`EPIC_FROM_PATH_RE` anywhere in this file (grep-
//       clean, per the RD's own verification step).
import { Children, isValidElement, useEffect, useMemo, useState, type ReactNode } from 'react'
import ReactMarkdown, { type Components } from 'react-markdown'
import remarkGfm from 'remark-gfm'
import rehypeHighlight from 'rehype-highlight'
import { RefreshCw } from 'lucide-react'
import { createTopicSubscription } from '../../hooks/topicSubscription'
import type { QueryInvalidationClient } from '../../hooks/queryInvalidationClient'
import { resolveEntityRef } from '../../../shared/resolveEntityRef'
import type { EntityRef } from '../../../shared/entity'
import { useProjects } from '../../knowledge/hooks/useKnowledge'
import { DiffBlock } from './DiffBlock'
import { EvidenceChip } from '../../artifacts/EvidenceChip'
import { isEvidenceImage, isEvidencePath } from '../../artifacts/evidenceUrl'
import type { RunArtifactScope } from '../../../shared/runArtifacts'
import { EntityChip } from './EntityChip'
import { cx } from './classNames'
import {
  findCitations,
  parseCitationHref,
  remarkSourceCitations,
  useCitationRoots,
  wholeCitation,
  type SourceCitation
} from './sourceCitations'

// Recursively flattens a rendered node tree back to its plain text. After
// rehype-highlight runs, a code block's children are <span> elements, so
// this rebuilds the original source by concatenating every text node in
// order (unchanged from the port -- no router coupling here).
function nodeToText(node: ReactNode): string {
  if (node == null || typeof node === 'boolean') return ''
  if (typeof node === 'string') return node
  if (typeof node === 'number') return String(node)
  if (Array.isArray(node)) return node.map(nodeToText).join('')
  if (isValidElement(node)) {
    return nodeToText((node.props as { children?: ReactNode }).children)
  }
  return ''
}

// The <pre> element wraps a single <code> child; return it (or null).
function findCodeChild(children: ReactNode) {
  for (const child of Children.toArray(children)) {
    if (isValidElement(child)) return child
  }
  return null
}

/**
 * Resolves `href` (a relative link found inside the markdown body) against
 * `basePath` (the viewer's own cfab-dir-relative `path` prop) into a
 * cfab-dir-relative path -- the same way a browser resolves a relative
 * URL against the current document's location, but over plain `/`-joined
 * store-path segments (R5b). Collapses `.`/`..` segments; never touches the
 * filesystem.
 */
function resolveRelativePath(href: string, basePath: string): string {
  const baseDir = basePath.split('/').slice(0, -1)
  const combined = [...baseDir, ...href.split('/')]
  const resolved: string[] = []
  for (const segment of combined) {
    if (segment === '' || segment === '.') continue
    if (segment === '..') {
      resolved.pop()
      continue
    }
    resolved.push(segment)
  }
  return resolved.join('/')
}

const EXTERNAL_LINK_RE = /^https?:\/\//

interface RunDocumentContext {
  runId: string
  scope: RunArtifactScope
  /** The cfab-dir-relative run folder the document sits in. */
  folder: string
}

// Only a document that is itself a run artifact can name evidence; its run folder is where the paths resolve.
function runDocumentContext(path: string | undefined): RunDocumentContext | null {
  if (!path) return null
  const ref = resolveEntityRef(path)
  if (ref?.entityType !== 'run-artifact' || ref.ref.name.includes('/')) return null
  const folder = path.split('/').slice(0, -1).join('/')
  const scope: RunArtifactScope = ref.ref.mirror ? { kind: 'mirror', ...ref.ref.mirror } : { kind: 'run' }
  return { runId: ref.ref.run, scope, folder }
}

// Imported on click: the workbench opener pulls in the panel registry, which imports this viewer.
async function openCitation(citation: SourceCitation, root: string): Promise<void> {
  const { openSourceCitation } = await import('../../workbench/openEntity')
  openSourceCitation(citation.projectId, root, citation.relPath, citation.line, citation.endLine)
}

function citationLabel(citation: SourceCitation): string {
  const range = citation.line === undefined ? '' : `:${citation.line}${citation.endLine === undefined ? '' : `-${citation.endLine}`}`
  return `${citation.projectId}:${citation.relPath}${range}`
}

export interface MarkdownViewerProps {
  content: string
  className?: string
  /**
   * The viewer's own entity context (R5a) -- a cfab-dir-relative store
   * path. Load-bearing for both the LiveReloadBar (c) and internal store-
   * link resolution (b), which normalizes a relative `href` against it.
   * Omitted entirely -> static render, no LiveReloadBar, internal links
   * resolve only if already store-root-relative (degrade gracefully).
   */
  path?: string
  /** An already-resolved ref for this same document, if the caller has one (R5a) -- this component doesn't require it (`path` alone is enough for link resolution + LiveReload), but a consumer may want it for a header/breadcrumb of its own. */
  entityRef?: EntityRef
  /** Invoked when a resolved internal link's EntityChip is activated (R5b) -- the same injected `onOpenEntity` pattern as R3; the panel binds it to `openTab(entityRef)`. Omitted -> resolved chips render but do nothing on click (never a router fallback). */
  onOpenEntity?: (ref: EntityRef) => void
}

/**
 * The LiveReloadBar's data (R5c). Rides `file:{path}` directly through D:4's
 * `createTopicSubscription` (the same framework-free core `useTopic` itself
 * wraps) with a purpose-built invalidation client whose `invalidateQueries`
 * re-reads the file -- `useTopic`'s own React-hook form has no callback
 * surface (it only integrates with an app-wide query-cache client, which no
 * panel FRD has installed yet); this is D:8's "own the subscribe-and-reflow"
 * half of the R5c split with D:4 ("owns the watcher + topic plumbing").
 */
function useLiveReload(path: string | undefined, initialContent: string) {
  const [content, setContent] = useState(initialContent)
  const [flash, setFlash] = useState(false)
  const [updatedLabel, setUpdatedLabel] = useState<string | null>(null)

  // A genuinely different document (new path/content pair, e.g. the
  // consumer re-used this component instance for a different open tab)
  // resets the local reload state. This is a recognized derived-state reset:
  // functionally correct (costs one extra render). Suppressed per QC triage
  // guidance rather than restructuring the hook.
  /* eslint-disable react-hooks/set-state-in-effect */
  useEffect(() => {
    setContent(initialContent)
    setUpdatedLabel(null)
  }, [path, initialContent])
  /* eslint-enable react-hooks/set-state-in-effect */

  useEffect(() => {
    if (!path) return undefined
    if (typeof window === 'undefined' || !window.cfab) return undefined

    async function reRead(currentPath: string): Promise<void> {
      try {
        const result = await window.cfab.store.readArtifact(currentPath)
        if (!result.exists) return
        setContent(result.content)
        setUpdatedLabel('Updated by planner just now')
        setFlash(true)
        window.setTimeout(() => setFlash(false), 1200)
      } catch {
        // Degrade gracefully -- a failed re-read leaves the last-known
        // content on screen, never a crash.
      }
    }

    const reReadClient: QueryInvalidationClient = {
      invalidateQueries: () => void reRead(path)
    }

    const subscription = createTopicSubscription(
      `file:${path}`,
      window.cfab.watch,
      window.cfab.events,
      undefined,
      reReadClient
    )
    return () => subscription.dispose()
  }, [path])

  // No path, or the D:4 feed never actually fired -> `updatedLabel` stays
  // `null` forever, so the bar never renders (degrade gracefully, R5c).
  return { content, showBar: updatedLabel !== null, flash, updatedLabel }
}

function LiveReloadBar({ label, flash }: { label: string; flash: boolean }) {
  return (
    <div className={cx('cfab-livereload-bar', flash && 'cfab-livereload-bar--flash')}>
      <RefreshCw size={12} className={flash ? 'cfab-spin' : undefined} aria-hidden="true" />
      <span>{label}</span>
    </div>
  )
}

export function MarkdownViewer({ content, className = '', path, onOpenEntity }: MarkdownViewerProps) {
  const { content: liveContent, showBar, flash, updatedLabel } = useLiveReload(path, content)
  const handleOpenEntity = onOpenEntity ?? (() => {})
  const { data: projectsResponse } = useProjects()
  const projectIdKey = (projectsResponse?.projects ?? []).map((project) => project.id).sort().join('\n')
  const projectIds = useMemo(() => new Set(projectIdKey ? projectIdKey.split('\n') : []), [projectIdKey])
  const citedProjectIds = useMemo(
    () => findCitations(liveContent, projectIds).map((match) => match.citation.projectId),
    [liveContent, projectIds]
  )
  const citationRoots = useCitationRoots(citedProjectIds)
  const runContext = useMemo(() => runDocumentContext(path), [path])
  const remarkPlugins = useMemo(() => [remarkGfm, remarkSourceCitations(projectIds)], [projectIds])

  function renderCitation(citation: SourceCitation, children: ReactNode) {
    const root = citationRoots.get(citation.projectId)
    if (root === undefined) return <span>{children}</span>
    if (root === null) {
      return (
        <span
          className="cfab-markdown__citation--unresolved"
          title={`${citation.projectId} not found locally — set Project roots or Locate…`}
        >
          {children}
        </span>
      )
    }
    return (
      <a
        href="#"
        className="cfab-markdown__citation"
        title={`Open ${citationLabel(citation)}`}
        onClick={(event) => {
          event.preventDefault()
          void openCitation(citation, root)
        }}
      >
        {children}
      </a>
    )
  }

  function renderLink(href: string | undefined, children: ReactNode) {
    if (!href) return <span>{children}</span>

    const citation = parseCitationHref(href)
    if (citation) return renderCitation(citation, children)

    if (EXTERNAL_LINK_RE.test(href)) {
      return (
        <a href={href} target="_blank" rel="noopener noreferrer" className="cfab-markdown__link">
          {children}
          <span className="cfab-markdown__external-glyph">↗</span>
        </a>
      )
    }

    // Internal link -- normalize against the viewer's own `path`, then
    // resolve through R4. Unresolvable (or no `path` to normalize against
    // and the raw href isn't itself store-root-relative) -> inert, never a
    // route (there is no router in this scaffold, handoff D9).
    const normalized = path ? resolveRelativePath(href, path) : href.replace(/^\.\//, '')
    const entityRef = resolveEntityRef(normalized)
    if (entityRef) {
      return (
        <EntityChip target={entityRef} onOpenEntity={handleOpenEntity} className="cfab-markdown__link-chip" />
      )
    }
    return <span className="cfab-markdown__inert-link">{children}</span>
  }

  // Only data: images and the document's own evidence load; anything else stays an inert placeholder, never a request.
  function renderImage(src: string | undefined, alt: string) {
    if (src?.startsWith('data:')) return <img src={src} alt={alt} className="cfab-markdown__img" />
    if (src && path && runContext && !/^[a-z][a-z0-9+.-]*:/i.test(src)) {
      const resolved = resolveRelativePath(src, path)
      const name = resolved.startsWith(`${runContext.folder}/`) ? resolved.slice(runContext.folder.length + 1) : ''
      if (isEvidencePath(name) && isEvidenceImage(name)) {
        return (
          <EvidenceChip
            runId={runContext.runId}
            scope={runContext.scope}
            path={name}
            caption={alt || undefined}
            onOpenEntity={handleOpenEntity}
          />
        )
      }
    }
    return (
      <span className="cfab-markdown__img-placeholder" title={src ? `Image not loaded: ${src}` : undefined}>
        [image{alt ? `: ${alt}` : ''}]
      </span>
    )
  }

  const components: Components = {
    h1: ({ children }) => <h1 className="cfab-markdown__h1">{children}</h1>,
    h2: ({ children }) => <h2 className="cfab-markdown__h2">{children}</h2>,
    h3: ({ children }) => <h3 className="cfab-markdown__h3">{children}</h3>,
    h4: ({ children }) => <h4 className="cfab-markdown__h4">{children}</h4>,
    h5: ({ children }) => <h5 className="cfab-markdown__h5">{children}</h5>,
    h6: ({ children }) => <h6 className="cfab-markdown__h6">{children}</h6>,

    p: ({ children }) => <p className="cfab-markdown__p">{children}</p>,

    a: ({ href, children }) => renderLink(href, children),

    ul: ({ children }) => <ul className="cfab-markdown__ul">{children}</ul>,
    ol: ({ children }) => <ol className="cfab-markdown__ol">{children}</ol>,
    li: ({ children }) => <li className="cfab-markdown__li">{children}</li>,

    code: ({ className: codeClassName, children, ...props }) => {
      const isInline = !codeClassName
      if (isInline) {
        const text = nodeToText(children)
        if (runContext && isEvidencePath(text)) {
          return (
            <EvidenceChip runId={runContext.runId} scope={runContext.scope} path={text} onOpenEntity={handleOpenEntity} />
          )
        }
        const inlineCode = <code className="cfab-markdown__inline-code">{children}</code>
        const citation = wholeCitation(nodeToText(children), projectIds)
        return citation ? renderCitation(citation, inlineCode) : inlineCode
      }
      // Block code -- rehype-highlight has already tokenized this; the `pre`
      // override below decides diff vs. regular code block.
      return (
        <code className={codeClassName} {...props}>
          {children}
        </code>
      )
    },
    pre: ({ children }) => {
      const codeChild = findCodeChild(children)
      const codeProps = (codeChild?.props ?? {}) as { className?: string; children?: ReactNode }
      if (codeChild && /\blanguage-diff\b/.test(codeProps.className ?? '')) {
        return <DiffBlock diff={nodeToText(codeProps.children)} />
      }
      return <pre className="cfab-markdown__pre">{children}</pre>
    },

    blockquote: ({ children }) => <blockquote className="cfab-markdown__blockquote">{children}</blockquote>,

    table: ({ children }) => (
      <div className="cfab-markdown__table-wrap">
        <table className="cfab-markdown__table">{children}</table>
      </div>
    ),
    thead: ({ children }) => <thead className="cfab-markdown__thead">{children}</thead>,
    tbody: ({ children }) => <tbody className="cfab-markdown__tbody">{children}</tbody>,
    tr: ({ children }) => <tr className="cfab-markdown__tr">{children}</tr>,
    th: ({ children }) => <th className="cfab-markdown__th">{children}</th>,
    td: ({ children }) => <td className="cfab-markdown__td">{children}</td>,

    hr: () => <hr className="cfab-markdown__hr" />,

    img: ({ src, alt }) => renderImage(typeof src === 'string' ? src : undefined, alt ?? ''),

    input: ({ type, checked }) => {
      if (type === 'checkbox') {
        return <input type="checkbox" checked={checked} readOnly className="cfab-markdown__checkbox" />
      }
      return <input type={type} />
    },

    strong: ({ children }) => <strong className="cfab-markdown__strong">{children}</strong>,
    em: ({ children }) => <em className="cfab-markdown__em">{children}</em>,
    del: ({ children }) => <del className="cfab-markdown__del">{children}</del>
  }

  return (
    <div className={cx('cfab-markdown', className)}>
      {showBar && updatedLabel && <LiveReloadBar label={updatedLabel} flash={flash} />}
      <ReactMarkdown remarkPlugins={remarkPlugins} rehypePlugins={[rehypeHighlight]} components={components}>
        {liveContent}
      </ReactMarkdown>
    </div>
  )
}

export default MarkdownViewer

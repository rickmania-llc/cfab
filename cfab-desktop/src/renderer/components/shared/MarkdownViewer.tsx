// Renders store markdown. Links into the store become entity chips, source citations and evidence paths become links,
// ```diff blocks become `DiffBlock`, and a document with a `path` reloads when its file changes.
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

// The plain text of a rendered tree; after rehype-highlight a code block is nested spans.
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

function findCodeChild(children: ReactNode) {
  for (const child of Children.toArray(children)) {
    if (isValidElement(child)) return child
  }
  return null
}

/** Resolves a relative link against the document's store path, as a browser does with a URL. */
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
  /** The document's store-relative path: relative links resolve against it, and it is watched for changes. */
  path?: string
  /** Not used by this component. */
  entityRef?: EntityRef
  /** Called when an entity chip is clicked; without it the click does nothing. */
  onOpenEntity?: (ref: EntityRef) => void
}

/** The content, re-read when `file:{path}` changes. Uses `createTopicSubscription` as `useTopic` takes no callback. */
function useLiveReload(path: string | undefined, initialContent: string) {
  const [content, setContent] = useState(initialContent)
  const [flash, setFlash] = useState(false)
  const [updatedLabel, setUpdatedLabel] = useState<string | null>(null)

  // Another document in the same instance starts fresh.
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
        // A failed re-read keeps the last content.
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

    // A store link becomes a chip; one that resolves to nothing is inert, as there is no router to follow it.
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
      // Block code: `pre` below decides between a diff and plain code.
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

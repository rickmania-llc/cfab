import type { ReactNode } from 'react'
import type { SessionInfo } from '../../shared/ipc'
import type { DocumentContent, Feature } from '../../shared/types/planning'
import { NOTHING_YET, knowledgeDocument, plannerDocument, type ShownDocument, type StoredDocument } from '../../shared/bots/desk'
import { MarkdownSkeleton, MarkdownViewer } from '../components/shared'
import { useDocument, useIntegration, useKnowledgeChanges, useSystemDocument } from '../knowledge/hooks/useKnowledge'
import { useEpic, usePlan, useRD, useRoadmap } from '../planning/hooks/usePlanning'
import { openEntity } from '../workbench/openEntity'

/** The document that belongs to what a planner, a knowledge bot or a review of a project does. It is read again when it is saved. */
export function DeskDocument({ bot, feature }: { bot: SessionInfo; feature: Feature | undefined }) {
  if (bot.job === 'knowledge' || bot.job === 'review') return bot.link?.here && bot.link.project ? <OfProject bot={bot} project={bot.link.project} /> : <Page shown={null} />
  if (!bot.link?.here || !bot.link.epic) return <Page shown={null} />
  if (bot.link.feature) return feature ? <OfFeature bot={bot} feature={feature} epic={bot.link.epic} /> : <MarkdownSkeleton />
  return bot.link.roadmap ? <OfRoadmap bot={bot} epic={bot.link.epic} roadmap={bot.link.roadmap} /> : <OfEpic bot={bot} epic={bot.link.epic} />
}

function stored(slug: string | undefined, data: DocumentContent | undefined): StoredDocument | null {
  return slug && data?.exists && data.content.trim() !== '' ? { slug, at: data.mtime ?? null } : null
}

function OfFeature({ bot, feature, epic }: { bot: SessionInfo; feature: Feature; epic: string }) {
  const [rdSlug, planSlug] = [feature.rds.at(-1)?.slug ?? '', feature.plans.at(-1)?.slug ?? '']
  const rd = useRD(epic, feature.slug, rdSlug)
  const plan = usePlan(epic, feature.slug, planSlug)
  // Until both are read it is not known which of them is missing.
  if ((rdSlug && !rd.data) || (planSlug && !plan.data)) return <MarkdownSkeleton />
  const shown = plannerDocument(bot, {
    frd: feature.frd_content.trim() === '' ? null : { slug: feature.slug, at: feature.frd_at ?? null },
    rd: stored(rdSlug, rd.data), plan: stored(planSlug, plan.data)
  })
  const text = shown?.kind === 'frd' ? feature.frd_content : shown?.kind === 'rd' ? rd.data?.content : plan.data?.content
  const path = shown?.kind === 'rd' ? rd.data?.path : shown?.kind === 'plan' ? plan.data?.path : undefined
  return <Page shown={shown} text={text} path={path} name={feature.name} />
}

function OfEpic({ bot, epic }: { bot: SessionInfo; epic: string }) {
  const { data } = useEpic(epic)
  return data === undefined ? <MarkdownSkeleton /> : <Page shown={plannerDocument(bot, NO_DOCUMENTS)} text={data?.description} name={data?.name} />
}

function OfRoadmap({ bot, epic, roadmap }: { bot: SessionInfo; epic: string; roadmap: string }) {
  const { data: view, isLoading } = useRoadmap(epic, roadmap)
  if (!view && isLoading) return <MarkdownSkeleton />
  return (
    <Page shown={plannerDocument(bot, NO_DOCUMENTS)} text={view?.summary ?? undefined} name={view?.name}>
      <button type="button" className="cfab-crew-link" onClick={() => openEntity({ entityType: 'roadmap', ref: { epic, roadmap } })}>Open the roadmap</button>
    </Page>
  )
}

const NO_DOCUMENTS = { frd: null, rd: null, plan: null }

function OfProject({ bot, project }: { bot: SessionInfo; project: string }) {
  const { data: changed } = useKnowledgeChanges(project)
  const shown = knowledgeDocument(bot, changed ?? [])
  const system = useSystemDocument(project, shown?.kind === 'system' ? shown.slug : '')
  const integration = useIntegration(shown?.kind === 'integration' ? shown.slug : '')
  const overview = useDocument(project, 'overview.md')
  if (!changed) return <MarkdownSkeleton />
  const [text, name] = shown?.kind === 'system' ? [system.data?.content, system.data?.name]
    : shown?.kind === 'integration' ? [integration.data?.content, integration.data?.name] : [overview.data?.content, project]
  return <Page shown={shown} text={text} name={name} />
}

const KINDS: Record<ShownDocument['kind'], string> = {
  frd: 'FRD', rd: 'RD', plan: 'Plan', epic: 'Epic', roadmap: 'Roadmap', system: 'System', integration: 'Integration', overview: 'Overview', none: ''
}

/** The scroll position is that of the same element, so a change of the text leaves it alone. */
function Page({ shown, text, path, name, children }: { shown: ShownDocument | null; text?: string; path?: string; name?: string; children?: ReactNode }) {
  if (!shown) return <p className="cfab-desk__nothing">{NOTHING_YET.document}</p>
  return (
    <div className="cfab-desk-document">
      {shown.heading && <p className="cfab-desk-document__writing" role="status">{shown.heading}</p>}
      <div key={`${shown.kind} ${shown.slug}`} className="cfab-desk__text">
        {shown.kind !== 'none' && <p className="cfab-desk-document__name">{KINDS[shown.kind]}{name && `: ${name}`}</p>}
        {children}
        {text?.trim() ? <MarkdownViewer content={text} path={path} onOpenEntity={openEntity} /> : <p>{NOTHING_YET.document}</p>}
      </div>
    </div>
  )
}

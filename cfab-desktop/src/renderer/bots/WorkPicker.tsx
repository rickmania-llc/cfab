import { useEffect, useMemo, useState } from 'react'
import { Ban, Folder, Lightbulb, Map as MapIcon, Mountain, type LucideIcon } from 'lucide-react'
import type { WorkflowName, WorkRef } from '../../shared/ipc'
import { NO_WORK, keyOfWork, searchWork, workChoices, type WorkChoice, type WorkSources } from '../../shared/bots/workChoice'
import { workForJob, type BuiltFeature } from '../../shared/bots/sendChoices'
import { getEpic, getEpics, getRoadmaps } from '../planning/planningStore'

const ICONS: Record<WorkRef['kind'], LucideIcon> = { epic: Mountain, feature: Lightbulb, roadmap: MapIcon, project: Folder }

async function readWork(job: WorkflowName | undefined): Promise<WorkSources & { features: readonly BuiltFeature[] }> {
  const needsFeatures = job === 'factory' || job === 'review'
  const [{ epics }, roadmaps, { projects }, features] = await Promise.all([
    getEpics(), getRoadmaps(), window.cfab.store.getProjects(), needsFeatures ? window.cfab.store.getFloor().then((floor) => floor.features) : []
  ])
  const read = await Promise.all(epics.map(({ slug }) => getEpic(slug).catch(() => null)))
  return {
    epics: read.filter((epic) => epic !== null),
    roadmaps: roadmaps.state === 'ok' ? roadmaps.data.flatMap((entry) => (entry.valid ? [entry] : [])) : [],
    projects: projects.map(({ id, display_name }) => ({ id, name: display_name || id })),
    features
  }
}

export interface WorkPickerProps {
  chosen: WorkRef | null | undefined
  onChoose: (choice: WorkChoice) => void
  /** Whether `No work` is offered; it is then always there, whatever is searched. */
  hasNone?: boolean
  /** Only the work that a bot of this job can do. */
  job?: WorkflowName
}

/** A search over everything in the store that a bot can work on. */
export function WorkPicker({ chosen, onChoose, hasNone = true, job }: WorkPickerProps) {
  const [query, setQuery] = useState('')
  const [sources, setSources] = useState<Awaited<ReturnType<typeof readWork>> | null>(null)
  const [reason, setReason] = useState<string | null>(null)
  useEffect(() => {
    let isGone = false
    readWork(job).then(
      (found) => { if (!isGone) setSources(found) },
      (error: unknown) => { if (!isGone) setReason(error instanceof Error ? error.message : String(error)) }
    )
    return () => { isGone = true }
  }, [job])

  const all = useMemo(() => (!sources ? [] : job ? workForJob(job, sources, sources.features) : workChoices(sources)), [sources, job])
  const shown = [...(hasNone ? [NO_WORK] : []), ...searchWork(all, query)]
  return (
    <div className="cfab-work-picker">
      <input type="search" autoFocus aria-label="Find work" placeholder="Find an epic, feature, roadmap or project" value={query} onChange={(event) => setQuery(event.target.value)} />
      {reason && <p className="cfab-dialog__error" role="alert">{reason}</p>}
      <ul className="cfab-work-picker__list">
        {shown.map((choice) => {
          const { work, title, epicTitle } = choice
          const Icon = work ? ICONS[work.kind] : Ban
          return (
            <li key={keyOfWork(work)}>
              <button type="button" className="cfab-work-picker__choice" aria-pressed={chosen !== undefined && keyOfWork(chosen) === keyOfWork(work)} onClick={() => onChoose(choice)}>
                <Icon size={13} aria-hidden="true" />
                {epicTitle && <span className="cfab-bot-work__epic">{epicTitle} /</span>}
                <span>{title}</span>
              </button>
            </li>
          )
        })}
      </ul>
      {!sources && !reason && <p role="status">Reading the store…</p>}
      {sources && shown.length === (hasNone ? 1 : 0) && <p>Nothing fits.</p>}
    </div>
  )
}

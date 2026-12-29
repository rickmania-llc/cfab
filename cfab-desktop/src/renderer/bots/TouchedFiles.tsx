import { useEffect, useMemo, useState } from 'react'
import type { ProjectFile, SessionInfo, TouchedFiles as Touched } from '../../shared/ipc'
import type { GitChangeList } from '../../shared/types/git'
import { NOTHING_YET, fileRows, filesHeading, whyNoFiles } from '../../shared/bots/desk'
import { shortPath } from '../../shared/bots/botText'
import { FILES_EVERY_MS } from '../../shared/sessionLimits'
import { useKnownRuns } from '../factory/knownRuns'
import { useProjects } from '../knowledge/hooks/useKnowledge'
import { openProjectFile } from '../workbench/openEntity'
import { TIME_ZONE } from './tooltip'
import { Ticking } from './botClock'

/** The files a bot has written; a run's come from its branch, which has also what its helpers wrote. */
export function TouchedFiles({ bot }: { bot: SessionInfo }) {
  const branch = useBranchOf(bot)
  const changes = useBranchChanges(branch, `${bot.run?.done} ${bot.doing} ${bot.look}`)
  if (branch && changes) return <BranchFiles branch={branch} changes={changes} />
  return <OwnFiles bot={bot} />
}

interface Branch {
  root: string
  project: string
  base: string
  head: string
}

function useBranchOf({ job, run, link }: SessionInfo): Branch | null {
  const runs = useKnownRuns()
  const { data } = useProjects()
  return useMemo(() => {
    const id = run?.id ?? link?.runId
    const known = job === 'factory' && id ? runs?.find(({ run_id }) => run_id === id) : undefined
    const project = data?.projects.find(({ path }) => path !== '' && path === known?.project_root)
    return known?.base_branch && known.dev_branch && project ? { root: project.path, project: project.id, base: known.base_branch, head: known.dev_branch } : null
  }, [job, run?.id, link?.runId, runs, data])
}

/** Null until it was read, and for a branch that is gone. */
function useBranchChanges(branch: Branch | null, news: string): GitChangeList | null {
  const [changes, setChanges] = useState<{ of: Branch; found: GitChangeList | null } | null>(null)
  useEffect(() => {
    if (!branch) return
    let isGone = false
    void window.cfab.git.compare(branch.root, branch.base, branch.head).then(
      (found) => { if (!isGone) setChanges({ of: branch, found: found.ok ? found : null }) }, () => { if (!isGone) setChanges({ of: branch, found: null }) }
    )
    return () => { isGone = true }
  }, [branch, news])
  return changes?.of === branch ? changes.found : null
}

function FileLine({ name, title, note, file }: { name: string; title: string; note: string; file: ProjectFile | null }) {
  return (
    <li className="cfab-desk-file" title={title}>
      {file ? <button type="button" className="cfab-crew-link" onClick={() => openProjectFile(file)}>{name}</button> : <span>{name}</span>}
      <span className="cfab-desk-file__note">{note}</span>
    </li>
  )
}

const CODES: Readonly<Record<string, string>> = { A: 'new', D: 'deleted', R: 'renamed', M: '' }

function BranchFiles({ branch: { root, project, base, head }, changes: { changes } }: { branch: Branch; changes: GitChangeList }) {
  return (
    <div className="cfab-desk__text">
      <h3 className="cfab-desk__heading">Changed on {head} since {base}</h3>
      {changes.length === 0 && <p>{NOTHING_YET.files}</p>}
      <ul className="cfab-desk-files">
        {changes.map(({ path, oldPath, code }) => (
          <FileLine key={path} name={path} title={path} note={CODES[code] ?? ''} file={{ root, relPath: path, project, changed: { base, head, ...(oldPath ? { oldRelPath: oldPath } : {}) } }} />
        ))}
      </ul>
    </div>
  )
}

function OwnFiles({ bot }: { bot: SessionInfo }) {
  const { data } = useProjects()
  const [touched, setTouched] = useState<Touched | null>(null)
  const { id, doing, look } = bot
  const why = whyNoFiles(bot)
  const canAsk = why === null
  useEffect(() => {
    if (!canAsk) return
    let isGone = false
    const read = (): void => {
      if (document.visibilityState !== 'visible') return
      void window.cfab.sessions.files(id).then((found) => { if (!isGone && found) setTouched(found) }, () => {})
    }
    read()
    const interval = setInterval(read, FILES_EVERY_MS)
    return () => {
      isGone = true
      clearInterval(interval)
    }
  }, [id, canAsk, doing, look])

  if (why) return <p className="cfab-desk__nothing">{why}</p>
  if (!touched) return null
  const rows = fileRows(touched, data?.projects ?? [])
  return (
    <div className="cfab-desk__text">
      <h3 className="cfab-desk__heading"><Ticking text={(now) => filesHeading(touched.since, now, TIME_ZONE)} /></h3>
      {rows.length === 0 && <p>{NOTHING_YET.files}</p>}
      <ul className="cfab-desk-files">
        {rows.map(({ path, count, open }) => (
          <FileLine key={path} name={open?.relPath ?? shortPath(path, window.cfab.home)} title={path} note={count > 1 ? `${count} times` : ''} file={open} />
        ))}
      </ul>
    </div>
  )
}

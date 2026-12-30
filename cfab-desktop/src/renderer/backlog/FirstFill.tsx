import { useEffect, useRef, useState } from 'react'
import { placeText } from '../../shared/backlog/backlogRows'
import { counted } from '../../shared/backlog/backlogText'
import { readerOf } from '../../shared/backlog/compareRows'
import { canTick, FIRST_SWITCHES, fillCheck, fillFoot, fillHead, fillSwitches, isKept, shownGroups, switched, tickDecisions } from '../../shared/backlog/firstFill'
import { headBox } from '../../shared/backlog/marks'
import type { FirstFill as Fill } from '../../shared/backlogShapes'
import { useSessions } from '../bots/botsStore'
import { MarkdownViewer } from '../components/shared'
import { cx } from '../components/shared/classNames'
import { isOnRow } from './isOnRow'
import { ImpactPill, TypeWord } from './BacklogPills'
import { ProposalFrame } from './ProposalFrame'
import { useProposalWrites } from './useProposals'

export interface FirstFillProps {
  project: string
  proposal: Fill
  readAgain: () => void
  onBack: () => void
  discard: () => Promise<boolean>
}

export function FirstFill({ project, proposal, readAgain, onBack, discard }: FirstFillProps) {
  const [on, setOn] = useState(FIRST_SWITCHES)
  const [open, setOpen] = useState<readonly string[]>([])
  const head = useRef<HTMLInputElement>(null)
  const { sent, isPending, refused, choose, acceptAll } = useProposalWrites(project, proposal, readAgain)
  const isBeingRead = readerOf(proposal, useSessions()) !== null
  const groups = proposal.groups.map((group) => {
    const given = sent[group.group]
    return given?.do ? { ...group, decision: { do: given.do, impact: null, item: null, reason: null } } : group
  })
  const shown = shownGroups(groups, on)
  const tickable = shown.filter(canTick)
  const box = headBox(tickable.map(({ group }) => group), tickable.filter(isKept).map(({ group }) => group))
  const { title, text, isChecked } = fillHead({ groups, past_runs: proposal.past_runs })
  const foot = fillFoot(groups)
  const isDone = proposal.state === 'settled'

  useEffect(() => {
    if (head.current) head.current.indeterminate = box === 'mixed'
  }, [box])

  return (
    <ProposalFrame
      project={project} title={title} text={text} refused={refused} onBack={onBack} discard={discard} discardText="The result is thrown away. No item is kept, and past runs can be gone through again."
      foot={isDone ? 'Everything is done.' : isChecked ? foot : 'What the bot has not looked at yet cannot be kept.'}
      acts={
        <button
          type="button" className="cfab-backlog-btn cfab-backlog-btn--main" disabled={isPending || isDone || !isChecked}
          onClick={() => void acceptAll(foot)}
        >
          Keep these
        </button>
      }
    >
      <div className="cfab-segmented" role="group" aria-label="What is shown">
        {fillSwitches(groups).map(({ kind, label, count }) => (
          <button key={kind} type="button" aria-pressed={on.includes(kind)} className={cx('cfab-segmented__btn', on.includes(kind) && 'cfab-segmented__btn--active')} onClick={() => setOn(switched(on, kind))}>
            {label} <span className="cfab-backlog-count">{count}</span>
          </button>
        ))}
      </div>
      <table className="cfab-backlog-plain">
        <thead>
          <tr>
            <th className="cfab-backlog-table__box">
              <input ref={head} type="checkbox" aria-label="Keep all that are shown" checked={box === 'on'} disabled={tickable.length === 0} onChange={() => choose(tickDecisions(shown, box !== 'on'))} />
            </th>
            <th>Item</th><th className="cfab-backlog-table__type">Type</th><th className="cfab-backlog-table__impact">Impact</th><th className="cfab-backlog-table__state">Found by</th><th>Check</th>
          </tr>
        </thead>
        <tbody>
          {shown.map((group) => {
            const isOpen = open.includes(group.group)
            const toggle = (): void => setOpen(isOpen ? open.filter((each) => each !== group.group) : [...open, group.group])
            return (
              <tr key={group.group} className="cfab-backlog-plain__row--click" onClick={(event) => { if (isOnRow(event)) toggle() }}>
                <td><input type="checkbox" aria-label={`Keep: ${group.title}`} checked={isKept(group)} disabled={!canTick(group)} onChange={() => choose(tickDecisions([group], !isKept(group)))} /></td>
                <td>
                  <button type="button" className="cfab-backlog-link cfab-backlog-link--plain" aria-expanded={isOpen} onClick={toggle}>{group.title}</button>
                  {group.place?.path && <div className="cfab-backlog-mono cfab-backlog-muted">{placeText(group.place)}</div>}
                  {isOpen && (
                    <div className="cfab-backlog-fill__more">
                      {group.description && <MarkdownViewer content={group.description} />}
                      {group.consequence && <MarkdownViewer content={group.consequence} />}
                      {group.check?.note && <p>{group.check.note}</p>}
                      {group.check?.evidence.map(({ ref, note }, index) => <p key={index} className="cfab-backlog-muted"><span className="cfab-backlog-mono">{ref}</span> {note}</p>)}
                    </div>
                  )}
                </td>
                <td><TypeWord type={group.type} /></td>
                <td><ImpactPill impact={group.impact} /></td>
                <td>{counted(group.runs, 'run')}</td>
                <td>{fillCheck(group, isBeingRead)}</td>
              </tr>
            )
          })}
        </tbody>
      </table>
    </ProposalFrame>
  )
}

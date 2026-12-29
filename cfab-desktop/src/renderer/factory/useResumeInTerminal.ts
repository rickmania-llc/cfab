// "Resume in terminal…": one confirmation, then a factory session that runs the skill's own resume.
import { createElement, Fragment, useCallback, useState, type ReactNode } from 'react'
import { workflowIntent } from '../../shared/agentLaunch'
import type { SessionAttachment } from '../../shared/ipc'
import { REPLIES, isPaused } from '../../shared/runStatus'
import { ConfirmDialog, toastCliError, toastCliSuccess } from '../components/shared'
import { toCliToast } from '../cliError'
import { useOpenTerminal } from '../hooks/useOpenTerminal'
import { parsePlanPathSuffix } from './factoryDocPath'

export interface ResumeSubject {
  run_id: string
  status: string
  testing_pause?: unknown
  epic_slug?: string | null
  feature_slug?: string | null
  plan_path?: string
}

export function resumeCommand(runId: string): string {
  return `/cfab-factory resume ${runId}`
}

function featureAttachment(run: ResumeSubject): SessionAttachment | undefined {
  if (run.epic_slug && run.feature_slug) return { type: 'feature', ref: `${run.epic_slug}/${run.feature_slug}` }
  const match = /^planning\/epics\/([^/]+)\/features\/([^/]+)\//.exec(parsePlanPathSuffix(run.plan_path) ?? '')
  return match ? { type: 'feature', ref: `${match[1]}/${match[2]}` } : undefined
}

/** `a, b or c`. */
export function listed(items: readonly ReactNode[]): ReactNode[] {
  return items.flatMap((item, at) => (at === 0 ? [item] : [at === items.length - 1 ? ' or ' : ', ', item]))
}

function resumeConfirmMessage(run: ResumeSubject): ReactNode {
  const code = (text: string) => createElement('code', null, text)
  return createElement(
    Fragment,
    null,
    createElement(
      'p',
      null,
      'Opens a factory session that runs ',
      code(resumeCommand(run.run_id)),
      '. Only resume when the session that was driving this run has ended: two sessions driving one run corrupt it.'
    ),
    isPaused(run) &&
      createElement(
        'p',
        null,
        'If the waiting session is still open, reply ',
        listed(REPLIES.map(({ text }) => createElement('code', { key: text }, text))),
        ' there instead.'
      )
  )
}

export interface ResumeInTerminal {
  /** Asks for confirmation, then opens the factory launch modal with the resume request. */
  requestResume: (run: ResumeSubject) => void
  /** The confirmation dialog; render it where it outlives the control that asked. */
  confirmDialog: ReactNode
}

export function useResumeInTerminal(): ResumeInTerminal {
  const openTerminal = useOpenTerminal()
  const [pending, setPending] = useState<ResumeSubject | null>(null)

  const requestResume = useCallback((run: ResumeSubject) => setPending(run), [])

  function handleConfirm(): void {
    if (!pending) return
    const run = pending
    setPending(null)
    const attachment = featureAttachment(run)
    openTerminal({
      agentType: 'factory',
      intent: workflowIntent('factory', ` resume ${run.run_id}`),
      ...(attachment ? { attachment } : {})
    })
      .then((result) => {
        if ('cancelled' in result) return
        toastCliSuccess(`Opened a factory terminal to resume ${run.run_id.slice(0, 8)}`)
      })
      .catch((err: unknown) => toastCliError(toCliToast(err)))
  }

  const confirmDialog = createElement(ConfirmDialog, {
    isOpen: pending !== null,
    isPending: false,
    title: pending ? `Resume ${pending.run_id} in a terminal?` : '',
    message: pending ? resumeConfirmMessage(pending) : null,
    confirmLabel: 'Resume in terminal',
    variant: 'default',
    onConfirm: handleConfirm,
    onClose: () => setPending(null)
  })

  return { requestResume, confirmDialog }
}

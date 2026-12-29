import { useCallback, useRef, useState, type ReactNode } from 'react'
import type { AgentClient, AgentLaunchSource } from '../../shared/ipc'
import { isLaunchRequestClosedError } from '../../shared/agentLaunch'
import {
  choiceFromValue,
  initialAgentLaunchForm,
  launchErrorText,
  preparedAgain,
  switchAgentClient,
  type AgentLaunchFormState
} from './agentLaunchForm'
import { handOverBox } from '../../shared/bots/nextStep'
import { clicked, type Launched, type LaunchOptions } from '../../shared/bots/sendBot'
import { useBotsStore, useSession } from '../bots/botsStore'
import { SecondBotQuestion } from '../bots/SecondBotQuestion'
import { likelyView } from './likelySize'
import { AgentLaunchDialog } from './AgentLaunchDialog'
import { AgentLaunchContext } from './AgentLaunchContext'

interface ActiveInteraction {
  interactionId: string
  source: AgentLaunchSource
  options?: LaunchOptions
  /** The tick of the user in the box about the old bot. */
  endsOld: boolean
  preparation?: Awaited<ReturnType<typeof window.cfab.agentLaunch.prepare>>
  form?: AgentLaunchFormState
  preparing: boolean
  prepareError?: string
  origin?: HTMLElement
  resolve: (result: Launched) => void
}

const EXPIRED_REVIEW = 'This launch review expired and was refreshed. Check the details, then launch again.'

function errorMessage(error: unknown): string {
  return launchErrorText(error)
}

export function AgentLaunchProvider({ children }: { children: ReactNode }) {
  const [active, setActive] = useState<ActiveInteraction | null>(null)
  const activeRef = useRef(active)
  activeRef.current = active
  const pendingPromise = useRef<Promise<Launched> | null>(null)

  const loadCapabilities = useCallback(async (
    launchRequestId: string,
    client: AgentClient,
    refresh = false,
    allowReprepare = true
  ): Promise<void> => {
    try {
      const capability = await window.cfab.agentLaunch.capabilities({
        scope: { kind: 'launchRequest', launchRequestId }, client, refresh
      })
      setActive((current) => current?.preparation?.launchRequestId === launchRequestId && current.form?.client === client
        ? { ...current, form: { ...current.form, capability, loadingCapabilities: false } }
        : current)
    } catch (error) {
      const current = activeRef.current
      if (
        allowReprepare && isLaunchRequestClosedError(error) &&
        current?.preparation?.launchRequestId === launchRequestId
      ) {
        reprepareRef.current(current.interactionId, EXPIRED_REVIEW)
        return
      }
      setActive((latest) => latest?.preparation?.launchRequestId === launchRequestId && latest.form?.client === client
        ? { ...latest, form: { ...latest.form, loadingCapabilities: false, error: errorMessage(error) } }
        : latest)
    }
  }, [])

  // A closed request (expired, cancelled, or already sealed) cannot be reused;
  // prepare the same source again, keeping the user's current choices.
  const reprepare = useCallback((interactionId: string, notice?: string): void => {
    const current = activeRef.current
    if (!current || current.interactionId !== interactionId || !current.form) return
    const client = current.form.client
    setActive((latest) => latest?.interactionId === interactionId && latest.form
      ? { ...latest, form: { ...latest.form, committing: true, error: undefined } }
      : latest)
    const flowId = crypto.randomUUID()
    void window.cfab.agentLaunch.prepare({ flowId, source: current.source }).then((nextPreparation) => {
      if (activeRef.current?.interactionId !== interactionId) {
        void window.cfab.agentLaunch.cancel(nextPreparation.launchRequestId)
        return
      }
      setActive((latest) => latest?.interactionId === interactionId && latest.form ? {
        ...latest,
        preparation: nextPreparation,
        form: preparedAgain(latest.form, notice)
      } : latest)
      void loadCapabilities(nextPreparation.launchRequestId, client, false, false)
    }).catch((error: unknown) => setActive((latest) => latest?.interactionId === interactionId && latest.form
      ? { ...latest, form: { ...latest.form, committing: false, needsNewPreparation: true, error: errorMessage(error) } }
      : latest))
  }, [loadCapabilities])
  const reprepareRef = useRef(reprepare)
  reprepareRef.current = reprepare

  const openAgentLaunch = useCallback((source: AgentLaunchSource, options?: LaunchOptions): Promise<Launched> => {
    if (pendingPromise.current) {
      document.querySelector<HTMLElement>('.cfab-agent-launch')?.focus()
      // The active caller alone owns its eventual result. A separate action
      // receives cancellation instead of accidentally treating another
      // origin's created session as its own (notably Restart replacement).
      return Promise.resolve({ kind: 'cancelled' })
    }
    let resolvePromise!: (result: Launched) => void
    const promise = new Promise<Launched>((resolve) => { resolvePromise = resolve })
    pendingPromise.current = promise
    const origin = document.activeElement instanceof HTMLElement ? document.activeElement : undefined
    const interactionId = crypto.randomUUID()
    const interaction = { interactionId, source, options, endsOld: true, preparing: true, origin, resolve: resolvePromise }
    activeRef.current = interaction
    setActive(interaction)
    const flowId = crypto.randomUUID()
    void window.cfab.agentLaunch.prepare({ flowId, source }).then((preparation) => {
      if (activeRef.current?.interactionId !== interactionId) {
        void window.cfab.agentLaunch.cancel(preparation.launchRequestId)
        return
      }
      const form = initialAgentLaunchForm(preparation)
      setActive((current) => current?.interactionId === interactionId
        ? { ...current, preparation, form, preparing: false }
        : current)
      void loadCapabilities(preparation.launchRequestId, form.client)
    }).catch((error: unknown) => {
      setActive((current) => current?.interactionId === interactionId
        ? { ...current, preparing: false, prepareError: errorMessage(error) }
        : current)
    })
    return promise
  }, [loadCapabilities])

  function finish(result: Launched): void {
    const current = activeRef.current
    activeRef.current = null
    setActive(null)
    pendingPromise.current = null
    current?.resolve(result)
    if (result.kind === 'cancelled') queueMicrotask(() => current?.origin?.isConnected && current.origin.focus())
  }

  function cancel(): void {
    if (active?.form?.committing) return
    if (active?.preparation) void window.cfab.agentLaunch.cancel(active.preparation.launchRequestId)
    finish({ kind: 'cancelled' })
  }

  function updateForm(update: (form: AgentLaunchFormState) => AgentLaunchFormState): void {
    setActive((current) => current?.form ? { ...current, form: update(current.form) } : current)
  }

  async function submit(): Promise<void> {
    const current = activeRef.current
    if (!current?.preparation || !current.form || current.form.committing) return
    if (current.form.needsNewPreparation) {
      reprepare(current.interactionId)
      return
    }
    const { preparation, form, options } = current
    const old = useBotsStore.getState().sessions.find(({ id }) => id === options?.oldId)
    updateForm((value) => ({ ...value, committing: true, error: undefined }))
    const click = await clicked(options, old, current.endsOld)
    if (activeRef.current?.interactionId !== current.interactionId) return
    if (click === 'stay') return updateForm((value) => ({ ...value, committing: false }))
    if (click === 'leave') {
      void window.cfab.agentLaunch.cancel(preparation.launchRequestId)
      return finish({ kind: 'cancelled' })
    }
    const { endsOld } = click
    void window.cfab.agentLaunch.commit({
      launchRequestId: preparation.launchRequestId,
      client: form.client,
      choices: form.choices,
      capabilityRef: form.capability?.capabilityRef,
      saveDefaults: form.saveDefaults,
      name: form.name,
      view: likelyView()
    }).then((result) => {
      if (result.kind === 'created') finish({ kind: 'created', session: result.session, endsOld })
      else updateForm((value) => ({
        ...value, committing: false, needsNewPreparation: true, error: result.message
      }))
    }).catch(async (error: unknown) => {
      try {
        const recovered = await window.cfab.agentLaunch.result(preparation.launchRequestId)
        if (recovered.kind === 'created') {
          finish({ kind: 'created', session: recovered.session, endsOld })
          return
        }
        if (recovered.kind === 'preProcessFailed') {
          updateForm((value) => ({
            ...value, committing: false, needsNewPreparation: true, error: recovered.message
          }))
          return
        }
        // No process exists for a closed token, so a fresh review is safe.
        if (recovered.kind === 'expired' || recovered.kind === 'cancelled' || recovered.kind === 'unknown') {
          reprepare(current.interactionId, EXPIRED_REVIEW)
          return
        }
      } catch {
        // Keep the original transport error below.
      }
      updateForm((value) => ({
        ...value,
        committing: false,
        error: `Launch status is unknown; no new process was requested. ${errorMessage(error)}`
      }))
    })
  }

  const old = useSession(active?.options?.oldId ?? null)

  return (
    <AgentLaunchContext.Provider value={{ openAgentLaunch }}>
      {children}
      {active && (
        <AgentLaunchDialog
          preparation={active.preparation}
          form={active.form}
          preparing={active.preparing}
          prepareError={active.prepareError}
          onClientChange={(client) => {
            if (!active.preparation) return
            updateForm((form) => switchAgentClient(form, client, active.preparation!))
            void loadCapabilities(active.preparation.launchRequestId, client)
          }}
          onModelChange={(value) => updateForm((form) => ({
            ...form,
            choices: { model: choiceFromValue(value), effort: { kind: 'cliDefault' } },
            requiresLegacyChoiceConfirmation: false,
            error: undefined
          }))}
          onEffortChange={(value) => updateForm((form) => ({
            ...form,
            choices: { ...form.choices, effort: choiceFromValue(value) },
            requiresLegacyChoiceConfirmation: false,
            error: undefined
          }))}
          onConfirmLegacyDefaults={() => updateForm((form) => ({
            ...form,
            choices: { model: { kind: 'cliDefault' }, effort: { kind: 'cliDefault' } },
            requiresLegacyChoiceConfirmation: false,
            error: undefined
          }))}
          onNameChange={(name) => updateForm((form) => ({ ...form, name }))}
          onSaveDefaultsChange={(saveDefaults) => updateForm((form) => ({ ...form, saveDefaults }))}
          onRefreshCapabilities={() => {
            if (!active.preparation || !active.form) return
            updateForm((form) => ({ ...form, loadingCapabilities: true, error: undefined }))
            void loadCapabilities(active.preparation.launchRequestId, active.form.client, true)
          }}
          onCancel={cancel}
          onSubmit={() => void submit()}
          options={active.options}
          old={old}
          box={active.options ? handOverBox(old, active.options.job, active.endsOld) : null}
          onBoxChange={(endsOld) => setActive((current) => current && { ...current, endsOld })}
        />
      )}
      <SecondBotQuestion />
    </AgentLaunchContext.Provider>
  )
}

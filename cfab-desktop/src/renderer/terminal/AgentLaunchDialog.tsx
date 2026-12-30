import { useEffect, useMemo, useRef, type KeyboardEvent } from 'react'
import { X } from 'lucide-react'
import type { AgentClient, AgentLaunchPreparation, SessionInfo } from '../../shared/ipc'
import {
  AGENT_CLIENT_LABELS,
  initialClientFor,
  isClientEnabled,
  offeredClients,
  renderInitialPrompt
} from '../../shared/agentLaunch'
import { madeName } from '../../shared/bots/appSessionName'
import type { HandOverBox } from '../../shared/bots/nextStep'
import type { LaunchOptions } from '../../shared/bots/sendBot'
import { shortPath } from '../../shared/bots/botText'
import { lowWarning } from '../../shared/usage'
import { HandOverPicture } from '../bots/HandOverPicture'
import { useDialogFocus } from '../components/shared/useDialogFocus'
import { useUsage } from '../hooks/useUsage'
import { agentLaunchDialogKeyAction, canSubmitAgentLaunch, capabilityWords, factorySettingsNote, formatCapabilityAge, type AgentLaunchFormState } from './agentLaunchForm'
import './agentLaunchDialog.css'

export interface AgentLaunchDialogProps {
  preparation?: AgentLaunchPreparation
  form?: AgentLaunchFormState
  preparing: boolean
  prepareError?: string
  onClientChange: (client: AgentClient) => void
  onModelChange: (value: string) => void
  onEffortChange: (value: string) => void
  onNameChange: (name: string) => void
  onSaveDefaultsChange: (checked: boolean) => void
  onRefreshCapabilities: () => void
  onConfirmLegacyDefaults: () => void
  onCancel: () => void
  onSubmit: () => void
  /** For a bot that takes over a piece of work. */
  options?: LaunchOptions
  old?: SessionInfo
  box: HandOverBox | null
  onBoxChange: (isTicked: boolean) => void
}

const NAME_FIELD = 'agent-launch-name'

function choiceValue(choice: AgentLaunchFormState['choices']['model']): string {
  return choice.kind === 'explicit' ? choice.value : ''
}

export function AgentLaunchDialog(props: AgentLaunchDialogProps) {
  const dialogRef = useRef<HTMLDivElement>(null)
  const { preparation, form, options, old, box } = props
  const prompt = preparation && form ? renderInitialPrompt(form.client, preparation.context.intent) : undefined
  const modelChoice = form?.choices.model
  const selectedModel = modelChoice?.kind === 'explicit'
    ? form?.capability?.models.find((model) => model.id === modelChoice.value)
    : form?.capability?.models.find((model) => model.id === form.capability?.defaultModel)
  const effortValues = selectedModel?.efforts ?? []
  const words = form && capabilityWords(form.client, form.capability, form.loadingCapabilities ? undefined : form.error)
  const factoryNote = preparation && factorySettingsNote(preparation.context.agentType)
  const usage = useUsage()
  const lowNote = form && lowWarning(usage.view, usage.hidden, form.client, usage.now)
  const canSubmit = Boolean(preparation && form && canSubmitAgentLaunch(form, preparation))
  const modelValues = useMemo(() => form?.capability?.models ?? [], [form?.capability])

  const isFocusHeld = useDialogFocus(dialogRef)
  useEffect(() => {
    dialogRef.current?.focus()
  }, [])

  function handleKeyDown(event: KeyboardEvent<HTMLDivElement>): void {
    event.stopPropagation()
    const target = event.target as HTMLElement
    const isInteractiveControl = Boolean(target.closest('button, select, input, textarea, [role="button"], [contenteditable="true"]'))
    const action = agentLaunchDialogKeyAction({
      key: event.key,
      composing: event.nativeEvent.isComposing,
      committing: Boolean(form?.committing),
      canSubmit,
      // A second Enter on a button that its first one disabled must not launch.
      interactiveTarget: isInteractiveControl || isFocusHeld(),
      isNameField: target.id === NAME_FIELD
    })
    if (action === 'cancel') {
      event.preventDefault()
      props.onCancel()
    } else if (action === 'submit') {
      event.preventDefault()
      props.onSubmit()
    } else if (event.key === 'Tab') {
      const focusable = dialogRef.current?.querySelectorAll<HTMLElement>(
        'button:not(:disabled), select:not(:disabled), input:not(:disabled), [tabindex="0"]'
      )
      if (!focusable?.length) return event.preventDefault()
      const first = focusable[0]
      const last = focusable[focusable.length - 1]
      if (event.shiftKey && (document.activeElement === first || document.activeElement === dialogRef.current)) {
        event.preventDefault()
        last.focus()
      } else if (!event.shiftKey && document.activeElement === last) {
        event.preventDefault()
        first.focus()
      }
    }
  }

  const modelAndEffort = form && (
    <>
      <label>Model
        <select
          value={choiceValue(form.choices.model)}
          disabled={form.committing}
          onChange={(event) => props.onModelChange(event.target.value)}
        >
          <option value="">Use CLI default</option>
          {modelChoice?.kind === 'explicit' && !modelValues.some((model) => model.id === modelChoice.value) && (
            <option value={modelChoice.value}>{modelChoice.value} (unavailable)</option>
          )}
          {modelValues.map((model) => <option key={model.id} value={model.id}>{model.label}</option>)}
        </select>
      </label>
      <label>Effort
        <select
          value={choiceValue(form.choices.effort)}
          disabled={form.committing}
          onChange={(event) => props.onEffortChange(event.target.value)}
        >
          <option value="">Use CLI default</option>
          {form.choices.effort.kind === 'explicit' && !effortValues.includes(form.choices.effort.value) && (
            <option value={form.choices.effort.value}>{form.choices.effort.value} (unavailable)</option>
          )}
          {effortValues.map((effort) => <option key={effort} value={effort}>{effort}</option>)}
        </select>
      </label>
    </>
  )

  return (
    <div className="cfab-agent-launch__overlay" data-cfab-modal-active="true">
      <div
        ref={dialogRef}
        className="cfab-agent-launch"
        role="dialog"
        aria-modal="true"
        aria-labelledby="agent-launch-title"
        tabIndex={-1}
        onKeyDown={handleKeyDown}
      >
        {options && <HandOverPicture options={options} old={old} />}
        <header className="cfab-agent-launch__header">
          <h2 id="agent-launch-title" className="cfab-dialog__title">{options?.title ?? 'Review agent launch'}</h2>
          <button className="cfab-dialog__close" aria-label="Close" disabled={form?.committing} onClick={props.onCancel}><X size={16} /></button>
        </header>
        <div className="cfab-agent-launch__body">
          {props.preparing && <p role="status">Preparing launch context…</p>}
          {props.prepareError && <p className="cfab-agent-launch__error" role="alert">{props.prepareError}</p>}
          {preparation && form && (
            <>
              {preparation.launchSettingsIssue && (
                <p className="cfab-agent-launch__error" role="alert">
                  Saved launch settings were invalid ({preparation.launchSettingsIssue}); defaults are in use. Save Settings to correct them.
                </p>
              )}
              <div className={options && 'cfab-agent-launch__choices'}>
              <label>Client
                <select
                  value={form.client}
                  disabled={offeredClients(preparation.launchSettings, preparation.context.clients).length < 2 || form.committing}
                  onChange={(event) => props.onClientChange(event.target.value as AgentClient)}
                >
                  {offeredClients(preparation.launchSettings, preparation.context.clients).map((client) => (
                    <option key={client} value={client}>{AGENT_CLIENT_LABELS[client]}</option>
                  ))}
                  {!offeredClients(preparation.launchSettings, preparation.context.clients).includes(form.client) && (
                    <option value={form.client}>{AGENT_CLIENT_LABELS[form.client]} ({isClientEnabled(preparation.launchSettings, form.client) ? 'not for this job' : 'disabled'})</option>
                  )}
                </select>
              </label>
              {modelAndEffort}
              </div>
              {box && (
                <label className="cfab-agent-launch__checkbox cfab-agent-launch__old">
                  <input
                    type="checkbox"
                    checked={box.isTicked}
                    disabled={form.committing || box.reason !== null}
                    onChange={(event) => props.onBoxChange(event.target.checked)}
                  />
                  <span>{box.label}<small>{box.reason ?? 'You can still reopen it from the feature.'}</small></span>
                </label>
              )}
              {!preparation.availability[form.client].available && (
                <p className="cfab-agent-launch__error" role="alert">
                  {preparation.availability[form.client].reason ?? `${form.client} is unavailable`}
                </p>
              )}
              {!isClientEnabled(preparation.launchSettings, form.client) && (
                <div className="cfab-agent-launch__error" role="alert">
                  The recorded {form.client} client is no longer enabled.{' '}
                  <button
                    type="button"
                    className="cfab-dialog__btn cfab-dialog__btn--secondary"
                    onClick={() => props.onClientChange(initialClientFor(preparation.launchSettings, preparation.context.clients))}
                  >
                    Use enabled client
                  </button>
                </div>
              )}
              {lowNote && <p className="cfab-agent-launch__low" role="status">{lowNote}</p>}
              {factoryNote && <p>{factoryNote}</p>}
              <label>Name (optional)
                <input
                  id={NAME_FIELD}
                  type="text"
                  value={form.name ?? ''}
                  maxLength={200}
                  disabled={form.committing}
                  placeholder={madeName(preparation.context.agentType, form.client, preparation.context.attachment, preparation.context.cwd)}
                  onChange={(event) => props.onNameChange(event.target.value)}
                />
              </label>
              <dl className="cfab-agent-launch__review">
                <div><dt>Initial request</dt><dd>{prompt ?? 'No initial request'}</dd></div>
                <div><dt>Directory</dt><dd title={preparation.context.cwd}>{shortPath(preparation.context.cwd, window.cfab.home)}</dd></div>
                <div><dt>Attachment</dt><dd>{preparation.context.attachment?.ref ?? 'None'}</dd></div>
              </dl>
              <label className="cfab-agent-launch__checkbox">
                <input
                  type="checkbox"
                  checked={form.saveDefaults}
                  disabled={form.committing}
                  onChange={(event) => props.onSaveDefaultsChange(event.target.checked)}
                />
                Save these {AGENT_CLIENT_LABELS[form.client]} defaults
              </label>
              {form.requiresLegacyChoiceConfirmation && (
                <div className="cfab-agent-launch__error" role="alert">
                  The original model and effort were not recorded.{' '}
                  <button type="button" className="cfab-dialog__btn cfab-dialog__btn--secondary" onClick={props.onConfirmLegacyDefaults}>
                    Use CLI defaults
                  </button>
                </div>
              )}
              {preparation.context.legacyTaskMissing && (
                <p role="status">No initial task was recorded; only the known workflow will be launched.</p>
              )}
              {form.loadingCapabilities && <p role="status">Checking model availability…</p>}
              {!form.loadingCapabilities && form.capability && !form.capability.lastKnown && (
                <p role="status">Models checked {formatCapabilityAge(form.capability.ageMs)}.</p>
              )}
              {form.capability?.lastKnown && <p role="status" title={words?.why}>{words?.line}</p>}
              {form.capability?.limitations.map((message) => <p key={message} role="status">{message}</p>)}
              <button
                type="button"
                className="cfab-dialog__btn cfab-dialog__btn--secondary cfab-agent-launch__refresh"
                disabled={form.committing || form.loadingCapabilities}
                onClick={props.onRefreshCapabilities}
              >
                {words?.button}
              </button>
              {form.error && <p className="cfab-agent-launch__error" role="alert">{form.error}</p>}
            </>
          )}
        </div>
        <footer className="cfab-agent-launch__actions">
          <button className="cfab-dialog__btn cfab-dialog__btn--cancel" disabled={form?.committing} onClick={props.onCancel}>Cancel</button>
          <button
            className="cfab-dialog__btn cfab-dialog__btn--primary"
            disabled={form?.committing || (!canSubmit && !form?.needsNewPreparation)}
            onClick={props.onSubmit}
          >
            {form?.committing ? 'Launching…' : form?.needsNewPreparation ? 'Review again' : options ? 'Send and go to its desk' : 'Launch'}
          </button>
        </footer>
      </div>
    </div>
  )
}

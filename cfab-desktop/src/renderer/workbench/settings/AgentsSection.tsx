// The Agents panel: enabled clients, per-client launch defaults and the default claude arguments.
import type { AgentClient, EnabledAgentClients } from '../../../shared/ipc'
import {
  AGENT_CLIENTS,
  AGENT_CLIENT_LABELS,
  enabledClientList,
  hasMultipleEnabledClients
} from '../../../shared/agentLaunch'
import { capabilityWords, formatCapabilityAge } from '../../terminal/agentLaunchForm'
import type { SettingsSectionContext } from './sectionRegistry'
import { settingsFieldId } from './settingsForm'

export function AgentsSection({ form, update, agentCapabilities }: SettingsSectionContext) {
  const { capabilities, errors: capabilityErrors, refresh: refreshCapability } = agentCapabilities
  const enabledList = enabledClientList({ enabledClients: form.enabledClients })
  return (
    <div className="cfab-settings-dialog__section">
      {form.agentLaunchIssue && (
        <div className="cfab-settings-dialog__warning" role="alert">
          Saved agent launch settings were invalid ({form.agentLaunchIssue}). Defaults are shown and in use;
          saving replaces the stored value.
        </div>
      )}

      <fieldset className="cfab-settings-dialog__group">
        <legend className="cfab-settings-dialog__label">Enabled agent clients</legend>
        <select
          id={settingsFieldId('enabledClients')}
          value={form.enabledClients}
          onChange={(event) => update('enabledClients', event.target.value as EnabledAgentClients)}
        >
          <option value="claude">Claude</option>
          <option value="codex">Codex</option>
          <option value="agy">Antigravity</option>
          <option value="both">Claude &amp; Codex</option>
          <option value="all">All (Claude, Codex, Antigravity)</option>
        </select>
        {hasMultipleEnabledClients({ enabledClients: form.enabledClients }) && (
          <label className="cfab-settings-dialog__inline-field">
            <span>Preferred client</span>
            <select
              id={settingsFieldId('preferredClient')}
              value={enabledList.includes(form.preferredClient) ? form.preferredClient : enabledList[0]}
              onChange={(event) => update('preferredClient', event.target.value as AgentClient)}
            >
              {enabledList.map((client) => (
                <option key={client} value={client}>{AGENT_CLIENT_LABELS[client]}</option>
              ))}
            </select>
          </label>
        )}
      </fieldset>

      {AGENT_CLIENTS.map((client) => {
        const modelKey = `${client}Model` as const
        const effortKey = `${client}Effort` as const
        const capability = capabilities[client]
        const words = capabilityWords(client, capability, capabilityErrors[client])
        const models = capability?.models ?? []
        const model = form[modelKey]
          ? models.find((candidate) => candidate.id === form[modelKey])
          : models.find((candidate) => candidate.id === capability?.defaultModel)
        const efforts = model?.efforts ?? []
        return (
          <fieldset key={client} className="cfab-settings-dialog__group">
            <legend className="cfab-settings-dialog__label">
              {AGENT_CLIENT_LABELS[client]} launch defaults
            </legend>
            <p className="cfab-settings-dialog__help">
              Capability check uses the saved terminal directory. Choices are revalidated in each actual launch directory.
            </p>
            <label className="cfab-settings-dialog__inline-field">
              <span>Model</span>
              <select
                id={settingsFieldId(modelKey)}
                value={form[modelKey]}
                onChange={(event) => update(modelKey, event.target.value)}
              >
                <option value="">Use CLI default</option>
                {form[modelKey] && !models.some((candidate) => candidate.id === form[modelKey]) && (
                  <option value={form[modelKey]}>{form[modelKey]} (unavailable)</option>
                )}
                {models.map((candidate) => <option key={candidate.id} value={candidate.id}>{candidate.label}</option>)}
              </select>
            </label>
            <label className="cfab-settings-dialog__inline-field">
              <span>Effort</span>
              <select
                id={settingsFieldId(effortKey)}
                value={form[effortKey]}
                onChange={(event) => update(effortKey, event.target.value)}
              >
                <option value="">Use CLI default</option>
                {form[effortKey] && !efforts.includes(form[effortKey]) && (
                  <option value={form[effortKey]}>{form[effortKey]} (unavailable)</option>
                )}
                {efforts.map((effort) => <option key={effort} value={effort}>{effort}</option>)}
              </select>
            </label>
            {capabilityErrors[client] && (
              <p className="cfab-settings-dialog__warning" role="alert">
                Model check failed: {capabilityErrors[client]}. Stored choices are preserved; press {words.button} to repeat it.
              </p>
            )}
            {!capability && !capabilityErrors[client] && (
              <p className="cfab-settings-dialog__help" role="status">Checking available models…</p>
            )}
            {capability?.lastKnown && <p className="cfab-settings-dialog__help" role="status" title={words.why}>{words.line}</p>}
            {capability && !capability.lastKnown && (
              <p className="cfab-settings-dialog__help" role="status">
                Models checked {formatCapabilityAge(capability.ageMs)}; press Refresh capabilities after changing your account or CLI.
              </p>
            )}
            <button
              type="button"
              className="cfab-dialog__btn cfab-dialog__btn--secondary"
              onClick={() => refreshCapability(client)}
            >
              {words.button}
            </button>
          </fieldset>
        )
      })}

      <label className="cfab-settings-dialog__field">
        <span className="cfab-settings-dialog__label">Default claude CLI arguments</span>
        <input
          id={settingsFieldId('claudeArgs')}
          type="text"
          value={form.claudeArgs}
          placeholder="(e.g. --dangerously-skip-permissions; not applied to plain shells)"
          onChange={(event) => update('claudeArgs', event.target.value)}
        />
      </label>

      {form.claudeArgsMigration.status !== 'notRequired' && (
        <div className="cfab-settings-dialog__warning" role="status">
          Legacy Claude arguments: {form.claudeArgsMigration.status}.
          {form.claudeArgsMigration.reasonCodes?.length
            ? ` Correct: ${form.claudeArgsMigration.reasonCodes.join(', ')}.`
            : ' Structured selectors now have one owner; the original raw text is retained locally for recovery.'}
        </div>
      )}
    </div>
  )
}

export default AgentsSection

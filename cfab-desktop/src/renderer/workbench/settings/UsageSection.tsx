// The Usage panel: whose subscription is shown, and which of its limits.
import { USAGE_CLIENTS, USAGE_NAMES } from '../../../shared/usage'
import { useUsage } from '../../hooks/useUsage'
import type { SettingsSectionContext } from './sectionRegistry'
import { hiddenLimits, settingsFieldId, withLimit } from './settingsForm'

const FIELDS = { claude: 'usageClaude', agy: 'usageAgy' } as const

export function UsageSection({ form, update }: SettingsSectionContext) {
  const { view } = useUsage()
  const hidden = hiddenLimits(form.usageHidden)
  return (
    <div className="cfab-settings-dialog__section">
      <p className="cfab-settings-dialog__help">
        The status bar shows how much of each subscription is left, and when it resets. The app asks the program itself
        every few minutes. This uses nothing of the subscription. An account that pays for each use has no limits, so
        nothing is shown for it.
      </p>
      {USAGE_CLIENTS.map((client) => {
        const field = FIELDS[client]
        const reading = view.readings.find((each) => each.client === client)
        const limits = reading?.limits ?? []
        return (
          <fieldset key={client} className="cfab-settings-dialog__group">
            <legend className="cfab-settings-dialog__label">{USAGE_NAMES[client].long}</legend>
            <label className="cfab-settings-dialog__field cfab-settings-dialog__field--checkbox">
              <input id={settingsFieldId(field)} type="checkbox" checked={form[field]} onChange={(event) => update(field, event.target.checked)} />
              Show its usage
            </label>
            {form[field] && limits.map(({ id, label }) => (
              <label key={id} className="cfab-settings-dialog__field cfab-settings-dialog__field--checkbox cfab-settings-dialog__field--inner">
                <input type="checkbox" checked={!hidden.includes(id)} onChange={(event) => update('usageHidden', withLimit(form.usageHidden, id, event.target.checked))} />
                {label}
              </label>
            ))}
            {form[field] && limits.length === 0 && <p className="cfab-settings-dialog__help">{reading?.reason ?? 'Its limits can be chosen here once it has answered.'}</p>}
          </fieldset>
        )
      })}
    </div>
  )
}

export default UsageSection

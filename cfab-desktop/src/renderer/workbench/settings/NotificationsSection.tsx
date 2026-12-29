// The Notifications panel: the notification policy and the waiting-detection thresholds.
import type { NotificationPolicyMode } from '../../../shared/ipc'
import { FieldError } from './FieldError'
import type { SettingsSectionContext } from './sectionRegistry'
import { settingsErrorId, settingsFieldId } from './settingsForm'

export function NotificationsSection({ form, errors, update }: SettingsSectionContext) {
  return (
    <div className="cfab-settings-dialog__section">
      <label className="cfab-settings-dialog__field">
        <span className="cfab-settings-dialog__label">Tell me about</span>
        <select
          id={settingsFieldId('notificationPolicyMode')}
          value={form.notificationPolicyMode}
          onChange={(event) => update('notificationPolicyMode', event.target.value as NotificationPolicyMode)}
        >
          <option value="all">Everything</option>
          <option value="waitingOnly">Only when a bot needs me</option>
          <option value="none">Nothing</option>
        </select>
      </label>

      <label className="cfab-settings-dialog__field">
        <span className="cfab-settings-dialog__label">Waiting-detection idle threshold (ms)</span>
        <input
          id={settingsFieldId('idleMs')}
          type="number"
          min={0}
          value={form.idleMs}
          aria-invalid={errors.idleMs ? true : undefined}
          aria-describedby={errors.idleMs ? settingsErrorId('idleMs') : undefined}
          onChange={(event) => update('idleMs', event.target.value)}
        />
        <span className="cfab-settings-dialog__help">Only for shells and agents this app holds itself.</span>
        <FieldError id={settingsErrorId('idleMs')} message={errors.idleMs} />
      </label>

      <label className="cfab-settings-dialog__field">
        <span className="cfab-settings-dialog__label">Notify-after threshold (ms)</span>
        <input
          id={settingsFieldId('notifyAfterMs')}
          type="number"
          min={0}
          value={form.notifyAfterMs}
          aria-invalid={errors.notifyAfterMs ? true : undefined}
          aria-describedby={errors.notifyAfterMs ? settingsErrorId('notifyAfterMs') : undefined}
          onChange={(event) => update('notifyAfterMs', event.target.value)}
        />
        <span className="cfab-settings-dialog__help">Only for shells and agents this app holds itself.</span>
        <FieldError id={settingsErrorId('notifyAfterMs')} message={errors.notifyAfterMs} />
      </label>
    </div>
  )
}

export default NotificationsSection

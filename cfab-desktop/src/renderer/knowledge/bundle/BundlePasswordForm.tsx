import type { BundlePreview } from './useBundlePreview'
import './bundle.css'

/** The prompt an encrypted bundle's preview stops at; submitting retries the preview with the password. */
export function BundlePasswordForm({ preview }: { preview: BundlePreview }) {
  const { password, setPassword, passwordError, unlock } = preview
  return (
    <form
      className="cfab-bundle-dialog__section"
      onSubmit={(event) => {
        event.preventDefault()
        if (password) unlock(password)
      }}
    >
      <div>This bundle is encrypted. Enter the password it was exported with.</div>
      <div className="cfab-bundle-dialog__password">
        <input
          type="password"
          value={password}
          onChange={(e) => setPassword(e.target.value)}
          aria-label="Bundle password"
          autoComplete="off"
        />
        <button type="submit" className="cfab-dialog__btn cfab-dialog__btn--primary" disabled={!password}>
          Unlock
        </button>
      </div>
      {passwordError && <div className="cfab-bundle-dialog__error">{passwordError}</div>}
    </form>
  )
}

export default BundlePasswordForm

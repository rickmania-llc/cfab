import { useState } from 'react'
import './bundle.css'

/** An encrypted export's password, shown once with a copy button; it is never stored anywhere else. */
export function PasswordOnce({ password }: { password: string }) {
  const [copied, setCopied] = useState(false)
  return (
    <div className="cfab-bundle-dialog__section">
      <div className="cfab-bundle-dialog__section-title">Bundle password</div>
      <div className="cfab-bundle-dialog__password">
        <input type="text" readOnly value={password} aria-label="Bundle password" className="cfab-bundle-dialog__mono" />
        <button
          type="button"
          className="cfab-dialog__btn cfab-dialog__btn--secondary"
          onClick={() => void navigator.clipboard.writeText(password).then(() => setCopied(true))}
        >
          {copied ? 'Copied' : 'Copy'}
        </button>
      </div>
      <div className="cfab-bundle-dialog__warning">
        This password is shown only once and cannot be recovered. The bundle cannot be imported without it.
      </div>
    </div>
  )
}

export default PasswordOnce

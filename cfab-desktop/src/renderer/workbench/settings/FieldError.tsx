// The inline message under a Settings field; inputs point at it with aria-describedby.
export interface FieldErrorProps {
  id: string
  message?: string
}

export function FieldError({ id, message }: FieldErrorProps) {
  if (!message) return null
  return (
    <span id={id} className="cfab-settings-dialog__error">
      {message}
    </span>
  )
}

export default FieldError

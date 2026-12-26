// A JSON value pretty-printed with a two-space indent, or the raw text with its parse error.
import './artifacts.css'

function prettyJson(value: unknown): string {
  return JSON.stringify(value, null, 2) ?? String(value)
}

export interface JsonViewProps {
  /** The parsed value; when absent, `raw` is parsed here. */
  value?: unknown
  raw?: string
  note?: string
}

export function JsonView({ value, raw, note }: JsonViewProps) {
  let text: string
  let error: string | null = null
  if (value !== undefined) {
    text = prettyJson(value)
  } else {
    try {
      text = prettyJson(JSON.parse(raw ?? ''))
    } catch (err) {
      error = err instanceof Error ? err.message : String(err)
      text = raw ?? ''
    }
  }
  return (
    <div className="cfab-artifact-json">
      {note && <p className="cfab-artifact-note">{note}</p>}
      {error && <p className="cfab-artifact-error">Not valid JSON: {error}</p>}
      <pre className="cfab-artifact-text">{text}</pre>
    </div>
  )
}

export default JsonView

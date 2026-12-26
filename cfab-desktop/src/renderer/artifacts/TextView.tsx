// A run artifact shown as plain text, for any kind with no dedicated viewer.
import './artifacts.css'

export function TextView({ content }: { content: string }) {
  return <pre className="cfab-artifact-text">{content}</pre>
}

export default TextView

// Parses a JSON artifact, checks its top-level shape, then renders the structured viewer; any failure falls
// back to the raw JSON, so a viewer never shows a blank panel or throws.
import { Component, type ErrorInfo, type ReactNode } from 'react'
import { JsonView } from './JsonView'

const UNRECOGNISED = 'Unrecognised shape — shown as JSON'

class ViewerBoundary extends Component<{ raw: string; children: ReactNode }, { failed: boolean }> {
  state = { failed: false }

  static getDerivedStateFromError(): { failed: boolean } {
    return { failed: true }
  }

  componentDidCatch(error: Error, info: ErrorInfo): void {
    console.warn('[artifacts] viewer fell back to JSON:', error.message, info.componentStack)
  }

  render(): ReactNode {
    return this.state.failed ? <JsonView raw={this.props.raw} note={UNRECOGNISED} /> : this.props.children
  }
}

export interface TolerantJsonViewProps<T> {
  raw: string
  /** The top-level shape check; returns the narrowed document, or `null` when the shape is not recognised. */
  accept: (value: unknown) => T | null
  render: (document: T) => ReactNode
}

export function TolerantJsonView<T>({ raw, accept, render }: TolerantJsonViewProps<T>) {
  let parsed: unknown
  try {
    parsed = JSON.parse(raw)
  } catch {
    return <JsonView raw={raw} />
  }
  const document = accept(parsed)
  if (document === null) return <JsonView value={parsed} note={UNRECOGNISED} />
  return <ViewerBoundary raw={raw}>{render(document)}</ViewerBoundary>
}

export default TolerantJsonView

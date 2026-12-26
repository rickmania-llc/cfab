/** A renderer-supplied id is used as one path segment only: never empty, a dot segment or a separator. */
export function isSafeSegment(value: unknown): value is string {
  return (
    typeof value === 'string' &&
    value.length > 0 &&
    value !== '.' &&
    value !== '..' &&
    !/[/\\\0]/.test(value)
  )
}

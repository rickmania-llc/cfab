/** Validate fields we consume while allowing additive client response fields. */
export function capabilityObject(value: unknown, field: string): Record<string, unknown> {
  if (!value || typeof value !== 'object' || Array.isArray(value)) {
    throw new Error(`${field} must be an object`)
  }
  return value as Record<string, unknown>
}

export function capabilityString(value: unknown, field: string, maxLength = 256): string {
  if (typeof value !== 'string' || value.length === 0 || value.length > maxLength || value.includes('\0')) {
    throw new Error(`${field} must be a nonempty string of at most ${maxLength} characters without NUL`)
  }
  return value
}

export function capabilityBoolean(value: unknown, field: string): boolean {
  if (value !== undefined && typeof value !== 'boolean') throw new Error(`${field} must be a boolean`)
  return value === true
}

export function capabilityEfforts(value: unknown, field: string, allowObjects = false): string[] {
  // A client may omit explicit effort support. A present but incompatible
  // effort field must not be silently interpreted as a valid capability set.
  if (value === undefined) return []
  if (!Array.isArray(value) || value.length > 16) throw new Error(`${field} must be an array of at most 16 efforts`)
  return [...new Set(value.map((item) => capabilityString(
    allowObjects && typeof item !== 'string' ? capabilityObject(item, field).reasoningEffort : item,
    field,
    64
  )))]
}

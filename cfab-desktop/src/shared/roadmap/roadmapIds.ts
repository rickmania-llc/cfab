// The CLI's roadmap name rules. Each one forbids a leading `-`, which the CLI would parse as an option.

const SAFE_SLUG = /^[A-Za-z0-9][A-Za-z0-9._-]*$/
const ROADMAP_SLUG = /^[a-z0-9][a-z0-9-]{0,63}$/
const ITEM_ID = /^[A-Za-z0-9][A-Za-z0-9._-]{0,31}$/

export function isEpicArg(value: unknown): value is string {
  return typeof value === 'string' && SAFE_SLUG.test(value) && !value.includes('..')
}

export function isFeatureArg(value: unknown): value is string {
  return isEpicArg(value)
}

export function isRoadmapSlug(value: unknown): value is string {
  return typeof value === 'string' && ROADMAP_SLUG.test(value)
}

export function isDocName(value: unknown): value is string {
  return isRoadmapSlug(value)
}

/** Refusing `..` keeps an id from ever acting as a path step where it is joined into a path. */
export function isItemId(value: unknown): value is string {
  return typeof value === 'string' && ITEM_ID.test(value) && !value.includes('..')
}

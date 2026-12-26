// A tiny conditional-classNames joiner (RD d8-shared-primitives R1). The
// port source's components lean on a `cn()` helper (`@/lib/utils`, a
// clsx/tailwind-merge wrapper) that composes Tailwind utility strings --
// this scaffold has no Tailwind (pre-flight finding) and no `clsx`
// dependency, so this module's equivalent is a plain truthy-join: every
// class name here is one of this module's own `.cfab-*` classes (never
// Tailwind utilities), so there is nothing for a merge step to deduplicate.
export function cx(...classes: ReadonlyArray<string | false | null | undefined>): string {
  return classes.filter((value): value is string => Boolean(value)).join(' ')
}

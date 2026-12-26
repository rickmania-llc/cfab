// Pure path-string helpers for the code domain (RD d13-code-panels R1/R2).
// `root` is whatever `store.resolveSourceRoot` returned (a native absolute
// path -- POSIX or Windows, depending on the host OS); `relPath` is always
// forward-slash joined (the `SourceEntry.path`/`source.listDir` convention,
// itself mirroring every other store-relative path in this app). These
// helpers are DISPLAY/identity conveniences only (breadcrumb, Monaco `Uri`,
// "Copy path") -- the actual main-process read/list calls always take
// `{root, relPath}` as two separate arguments, never a re-split joined
// string.

/** Joins `root` + `relPath` into the file's native absolute path. */
export function joinSourcePath(root: string, relPath: string): string {
  if (!relPath || relPath === '.') return root
  const usesBackslash = root.includes('\\') && !root.includes('/')
  const separator = usesBackslash ? '\\' : '/'
  const normalizedRoot = root.replace(/[\\/]+$/, '')
  const normalizedRel = usesBackslash ? relPath.split('/').join('\\') : relPath
  return `${normalizedRoot}${separator}${normalizedRel}`
}

/** Splits a root-relative path into breadcrumb segments (`src/checkout/cart.ts` -> `['src','checkout','cart.ts']`). */
export function breadcrumbSegments(relPath: string): string[] {
  return relPath.split('/').filter((segment) => segment.length > 0)
}

/** The last breadcrumb segment (the file/dir's own display name). */
export function baseName(relPath: string): string {
  const segments = breadcrumbSegments(relPath)
  return segments[segments.length - 1] ?? relPath
}

/** The parent directory's root-relative path (`''` for a root-level entry), used to build a child's own `relPath` inside `FileTree`. */
export function joinRelPath(parentRelPath: string, name: string): string {
  return parentRelPath ? `${parentRelPath}/${name}` : name
}

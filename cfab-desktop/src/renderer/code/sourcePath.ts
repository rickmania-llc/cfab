// `root` is a native absolute path; `relPath` always uses `/`. The results are for display and identity: reads pass
// `root` and `relPath` to the main process separately.

/** The file's native absolute path. */
export function joinSourcePath(root: string, relPath: string): string {
  if (!relPath || relPath === '.') return root
  const usesBackslash = root.includes('\\') && !root.includes('/')
  const separator = usesBackslash ? '\\' : '/'
  const normalizedRoot = root.replace(/[\\/]+$/, '')
  const normalizedRel = usesBackslash ? relPath.split('/').join('\\') : relPath
  return `${normalizedRoot}${separator}${normalizedRel}`
}

/** `src/checkout/cart.ts` -> `['src','checkout','cart.ts']` */
export function breadcrumbSegments(relPath: string): string[] {
  return relPath.split('/').filter((segment) => segment.length > 0)
}

export function baseName(relPath: string): string {
  const segments = breadcrumbSegments(relPath)
  return segments[segments.length - 1] ?? relPath
}

/** A child's root-relative path; `parentRelPath` is `''` at the root. */
export function joinRelPath(parentRelPath: string, name: string): string {
  return parentRelPath ? `${parentRelPath}/${name}` : name
}

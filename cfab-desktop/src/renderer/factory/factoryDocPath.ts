// Factory-run path helpers for the renderer; a run's own files are addressed through the shared run-artifact paths.

/**
 * The `planning/epics/...` tail of a run's absolute `plan_path`, which `resolveEntityRef` parses; null when there
 * is none.
 */
export function parsePlanPathSuffix(planPath: string | undefined): string | null {
  if (!planPath) return null
  const marker = 'planning/epics/'
  const index = planPath.replace(/\\/g, '/').indexOf(marker)
  if (index === -1) return null
  return planPath.slice(index)
}

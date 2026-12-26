// Factory-run path helpers for the renderer; a run's own files are addressed through the shared run-artifact paths.

/**
 * Best-effort epic/feature/plan-slug extraction from a run's own
 * `plan_path` (`RunStateSnapshot.plan_path`, an ABSOLUTE filesystem path
 * such as `/home/user/.cfab/planning/epics/{epic}/features/{feature}/
 * plans/{plan}.md`) -- the StoryGrid tile→plan cross-link (R2) needs a
 * `plan` `EntityRef{epic,feature,plan}`, which `RunStateSnapshot` doesn't
 * carry directly. Locates the `planning/epics/...` suffix (the same
 * segment vocabulary `resolveEntityRef.ts` already parses) and delegates to
 * it, rather than re-deriving the parse rules here. Returns `null` for a
 * missing/unrecognized `plan_path` -- degrade gracefully (no cross-link),
 * never a crash or a fabricated ref.
 */
export function parsePlanPathSuffix(planPath: string | undefined): string | null {
  if (!planPath) return null
  const marker = 'planning/epics/'
  const index = planPath.replace(/\\/g, '/').indexOf(marker)
  if (index === -1) return null
  return planPath.slice(index)
}

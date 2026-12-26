// Optional low-priority cold-start warm-up ping (RD d5-cli-invoker R6;
// Resolved Decisions OQ8). Fires one cheap, side-effect-free `cfab
// --version` call after the window is interactive to prime the Python
// import cache (~135ms fixed floor per the grail's latency profile) so the
// user's first real op hits the warm path. NOT required to meet C8 (the
// warm profile is already ~2.8x under the 500ms budget) -- kept isolated in
// its own module, a single call site, so it is trivially removable if
// profiling later proves it unnecessary: delete the one call in
// `main/index.ts` and this file, nothing else in the invoker core changes.

import { spawnCfab } from './spawn'

/**
 * Fires the warm-up ping. Fire-and-forget: `spawnCfab` never rejects, and
 * the result is intentionally discarded -- a failed or slow ping must never
 * surface anywhere or block anything (it runs after `did-finish-load`, off
 * the critical first-paint path, RD R6).
 */
export function fireWarmupPing(cfabDir: string): void {
  void spawnCfab(['--version'], { cfabDir })
}

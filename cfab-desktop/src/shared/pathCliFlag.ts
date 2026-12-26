// Whether a terminal's `cfab` differs from the one this app runs. Shared by the main process and About.

/** Flagged when another `cfab` is first on PATH and its version is unknown or not the app's CLI's. */
export function isPathCliFlagged(pathCli: { version: string | null } | null, cliVersion: string | null): boolean {
  return pathCli !== null && (pathCli.version === null || pathCli.version !== cliVersion)
}

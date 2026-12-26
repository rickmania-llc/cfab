// The About section's wording, kept apart from the component so the system harness can check it under plain Node.
import type { PrerequisiteName, SystemInfo } from './types/system'
import { isPathCliFlagged } from './pathCliFlag'

export function isCheckoutDrift(info: SystemInfo): boolean {
  return info.setup.phase === 'drifted' && info.setup.record?.origin === 'checkout'
}

export function phaseText(info: SystemInfo): string {
  switch (info.setup.phase) {
    case 'checking':
      return 'Checking the setup of this account…'
    case 'running':
      return 'Setting up CFAB for this account…'
    case 'current':
      return 'Set up and current.'
    case 'drifted':
      return isCheckoutDrift(info)
        ? "Deployed from a checkout; Repair replaces it with this app's copy."
        : 'Some deployed files differ from this version.'
    case 'never_set_up':
      return 'Not set up for this account yet.'
    case 'held':
      return 'Waiting: factory runs are in flight, so setup did not start by itself.'
    case 'failed':
      return 'The last setup failed.'
    case 'blocked':
      return 'Setup cannot run on this store as it is.'
    case 'unknown':
      return 'The setup of this account could not be checked.'
  }
}

export function shortCommit(commit: string | null): string | null {
  return commit ? commit.slice(0, 8) : null
}

export const PREREQUISITE_LABELS: Record<PrerequisiteName, string> = {
  claude: 'Claude Code',
  codex: 'Codex',
  agy: 'Antigravity (agy)',
  git: 'git',
  python3: 'python3'
}

export function cliSourceText(info: SystemInfo): string {
  return info.cli.bundled ? 'bundled with this app' : 'found on PATH'
}

/** The line About shows, and Copy includes, when a terminal would run a different `cfab`. */
export function pathCliFlagText(info: SystemInfo): string | null {
  if (!info.pathCli || !isPathCliFlagged(info.pathCli, info.cli.version)) return null
  return `A terminal outside this app runs a different cfab: ${info.pathCli.path} (version ${info.pathCli.version ?? 'unknown'}); this app uses its bundled one.`
}

/** Without a successful setup --check the prerequisites were never looked at, whatever the phase. */
export function prerequisitesChecked(info: SystemInfo): boolean {
  return info.setup.phase !== 'checking' && info.setup.phase !== 'unknown' && info.setup.storeState !== null
}

/** Every About row as plain text, for the Copy button. */
export function buildAboutCopyText(info: SystemInfo): string {
  const record = info.setup.record
  const lines = [
    `CFAB Desktop ${info.product.version}`,
    `Commit: ${info.product.commit ?? 'none'}`,
    `Build date: ${info.product.builtAt ?? 'none'}`,
    `CLI: ${info.cli.version ?? 'unknown'} (${cliSourceText(info)}, ${info.cli.executable})`
  ]
  const flag = pathCliFlagText(info)
  if (flag) lines.push(flag)
  lines.push(`Setup: ${info.setup.phase}`)
  if (record) {
    lines.push(`Set up from: ${record.origin ?? 'unknown'}, commit ${record.commit ?? 'unknown'}, at ${record.deployedAt ?? 'unknown'}`)
  }
  const checked = prerequisitesChecked(info)
  for (const name of Object.keys(PREREQUISITE_LABELS) as PrerequisiteName[]) {
    const entry = info.prerequisites[name]
    const state = !checked ? 'not checked' : entry.present ? entry.path ?? 'present' : 'missing'
    lines.push(`${PREREQUISITE_LABELS[name]}: ${state}`)
  }
  return lines.join('\n')
}

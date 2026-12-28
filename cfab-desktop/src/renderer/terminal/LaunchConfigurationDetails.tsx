import type { LaunchChoice, SessionInfo } from '../../shared/ipc'
import { AGENT_CLIENT_LABELS, renderInitialPrompt } from '../../shared/agentLaunch'
import { shortPath } from '../../shared/bots/botText'
import './terminal.css'

function choiceLabel(choice: LaunchChoice | undefined): string {
  if (!choice) return 'Not recorded'
  return choice.kind === 'cliDefault' ? 'Use CLI default' : choice.value
}

function startupLabel(session: SessionInfo): string {
  switch (session.launchStartup?.state) {
    case 'queued-at-launch': return 'Client started; initial request queued.'
    case 'awaiting-client-setup': return 'Client may need setup or input; check terminal.'
    case 'delivery-unknown': return 'Initial request supplied at launch; delivery not confirmed. Check the terminal.'
    case 'exited-unconfirmed': return `Process exited (${session.launchStartup.exitCode}); delivery was not confirmed.`
    default: return session.launchMetadata?.initialIntent.kind === 'none' ? 'No initial request' : 'Startup state not recorded'
  }
}

export function LaunchConfigurationDetails({ session }: { session: SessionInfo }) {
  if (session.agentType === 'shell') return null
  const metadata = session.launchMetadata
  const folder = metadata?.cwd ?? session.cwd
  const prompt = metadata
    ? renderInitialPrompt(metadata.client, metadata.initialIntent)
    : session.stagedCommand
  return (
    <details className="cfab-launch-details">
      <summary>Launch configuration</summary>
      <dl>
        <div><dt>Client</dt><dd>{AGENT_CLIENT_LABELS[metadata?.client ?? session.client ?? 'claude']}</dd></div>
        <div><dt>Model choice</dt><dd>{choiceLabel(metadata?.choices.model)}</dd></div>
        <div><dt>Effort choice</dt><dd>{choiceLabel(metadata?.choices.effort)}</dd></div>
        <div><dt>Executable version</dt><dd>{metadata?.executableVersion ?? 'Not recorded'}</dd></div>
        <div><dt>Initial request</dt><dd>{prompt ?? 'No initial task was recorded'}</dd></div>
        <div><dt>Directory</dt><dd title={folder}>{shortPath(folder, window.cfab.home)}</dd></div>
        <div><dt>Attachment</dt><dd>{metadata?.attachment?.ref ?? session.attachment?.ref ?? 'None'}</dd></div>
        {metadata?.restartSourceSessionId && <div><dt>Restarted from</dt><dd>{metadata.restartSourceSessionId}</dd></div>}
        {session.notHeld && <div><dt>Held by</dt><dd>this app, because {session.notHeld}</dd></div>}
        <div><dt>Startup</dt><dd>{startupLabel(session)}</dd></div>
      </dl>
    </details>
  )
}

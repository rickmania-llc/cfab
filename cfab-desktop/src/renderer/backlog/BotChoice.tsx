import type { AgentClient } from '../../shared/agentLaunch'
import { CLIENT_NAMES } from '../../shared/bots/botText'

export function BotChoice({ job, clients, value, onChange }: { job: string; clients: readonly AgentClient[]; value: AgentClient | undefined; onChange: (client: AgentClient) => void }) {
  if (clients.length === 0) return null
  if (clients.length === 1) return <p className="cfab-backlog-form__field">Bot<span className="cfab-backlog-form__value">{job}, {CLIENT_NAMES[clients[0]]}</span></p>
  return (
    <label className="cfab-backlog-form__field">
      Bot
      <select value={value ?? clients[0]} onChange={(event) => onChange(clients.find((client) => client === event.target.value) ?? clients[0])}>
        {clients.map((client) => <option key={client} value={client}>{job}, {CLIENT_NAMES[client]}</option>)}
      </select>
    </label>
  )
}

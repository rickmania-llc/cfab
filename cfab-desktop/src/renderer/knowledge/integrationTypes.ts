// Per-integration-type presentation shared by the graph's edges, legend,
// toolbar filter, and edge picker, so a type reads the same color/label/
// glyph wherever it appears. The type vocabulary is the CLI's
// `integration add --type` enum; anything outside it falls to `custom`.
import {
  Braces,
  Cable,
  Database,
  FileInput,
  Globe,
  KeyRound,
  MessageSquare,
  Puzzle,
  Radio,
  Waves,
  type LucideIcon
} from 'lucide-react'

export interface IntegrationTypeMeta {
  label: string
  icon: LucideIcon
  /** A `--cfab-edge-*` theme token, so it resolves anywhere and follows the active theme. */
  colorVar: string
}

const KNOWN_TYPES: Record<string, IntegrationTypeMeta> = {
  rest_api: { label: 'REST API', icon: Globe, colorVar: 'var(--cfab-edge-rest-api)' },
  graphql: { label: 'GraphQL', icon: Braces, colorVar: 'var(--cfab-edge-graphql)' },
  grpc: { label: 'gRPC', icon: Cable, colorVar: 'var(--cfab-edge-grpc)' },
  message_queue: { label: 'Message queue', icon: MessageSquare, colorVar: 'var(--cfab-edge-message-queue)' },
  database: { label: 'Database', icon: Database, colorVar: 'var(--cfab-edge-database)' },
  websocket: { label: 'WebSocket', icon: Radio, colorVar: 'var(--cfab-edge-websocket)' },
  event_stream: { label: 'Event stream', icon: Waves, colorVar: 'var(--cfab-edge-event-stream)' },
  file_exchange: { label: 'File exchange', icon: FileInput, colorVar: 'var(--cfab-edge-file-exchange)' },
  shared_auth: { label: 'Shared auth', icon: KeyRound, colorVar: 'var(--cfab-edge-shared-auth)' },
  custom: { label: 'Custom', icon: Puzzle, colorVar: 'var(--cfab-edge-custom)' }
}

/** The stroke an edge falls back to when it bundles integrations of more than one type. */
export const MIXED_EDGE_COLOR = 'var(--cfab-edge-mixed)'

export function integrationTypeMeta(type: string): IntegrationTypeMeta {
  return KNOWN_TYPES[type] ?? { ...KNOWN_TYPES.custom, label: type }
}

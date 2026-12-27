// Raw payload of `list projects`, with the CLI's own field names. Main process only.

/** One `data[]` entry; only the fields the app reads are declared. */
export interface CliProjectListEntry {
  id: string
  /** The CLI-resolved source directory; `null` when the project is not found on this machine. */
  path: string | null
  folder?: string
  path_source?: string
  archived?: boolean
}

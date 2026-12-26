// Raw `list projects` payload shape (R-H1, d16-desktop-punch-list) --
// field names verbatim against the installed `cfab` CLI
// (`cfab_cli/views/list_views/cmd.py`). Kept main-only, mirrors
// `contextTypes.ts`'s own "raw CLI wire shape, not a cross-boundary IPC
// contract" convention.

/** `list projects`'s `data[]` entry -- only the fields R-H1's allow-list actually needs are modeled; every other field (`name`, `stats`, ...) is real but irrelevant here. */
export interface CliProjectListEntry {
  id: string
  /** The CLI-resolved source directory; `null` when the project is not found on this machine. */
  path: string | null
  folder?: string
  path_source?: string
  archived?: boolean
}

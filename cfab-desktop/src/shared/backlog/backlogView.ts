// How the user last looked at a project's backlog. This is all that the app keeps of a backlog: the items are the
// store's, and a copy of them could say something else.

export const BACKLOG_COLUMNS = ['number', 'title', 'type', 'impact', 'state', 'seen', 'age', 'checked'] as const
export type BacklogColumn = (typeof BACKLOG_COLUMNS)[number]

export const STATES = ['open', 'planned', 'fixed', 'dismissed'] as const
export type StateFilter = (typeof STATES)[number] | 'all'
export const TYPES = ['bug', 'fix', 'vulnerability'] as const
export const IMPACTS = ['critical', 'high', 'medium', 'low'] as const

export interface BacklogFilter {
  state: StateFilter
  type: (typeof TYPES)[number] | null
  impact: (typeof IMPACTS)[number] | null
}

export interface BacklogSort {
  column: BacklogColumn
  isDown: boolean
}

export interface BacklogView {
  filter: BacklogFilter
  /** Nothing for the first order: the worst first, and of those the oldest. */
  sort: BacklogSort | null
  widths: { panel: number | null }
}

export const FIRST_VIEW: BacklogView = { filter: { state: 'open', type: null, impact: null }, sort: null, widths: { panel: null } }

export const viewKey = (project: string): string => `cfab.backlog.view.${project}`

const oneOf = <T>(values: readonly T[], value: unknown): T | null => values.find((each) => each === value) ?? null

export function viewFrom(text: string | null): BacklogView {
  try {
    const { filter, sort, widths } = JSON.parse(text ?? '') as Record<string, Record<string, unknown> | null | undefined>
    const column = oneOf(BACKLOG_COLUMNS, sort?.column)
    const panel = widths?.panel
    return {
      filter: {
        state: oneOf([...STATES, 'all' as const], filter?.state) ?? 'open', type: oneOf(TYPES, filter?.type), impact: oneOf(IMPACTS, filter?.impact)
      },
      sort: column && { column, isDown: sort?.isDown === true },
      widths: { panel: typeof panel === 'number' && Number.isFinite(panel) && panel > 0 ? panel : null }
    }
  } catch {
    return FIRST_VIEW
  }
}

/** Only the known keys, whatever else the caller's object holds. */
export function viewText({ filter, sort, widths }: BacklogView): string {
  return JSON.stringify({
    filter: { state: filter.state, type: filter.type, impact: filter.impact },
    sort: sort && { column: sort.column, isDown: sort.isDown },
    widths: { panel: widths.panel }
  })
}

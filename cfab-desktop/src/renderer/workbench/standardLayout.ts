// The single standard workbench state -- the only arrangement the app
// ships or applies. Formerly the "Planning" perspective, first of the four
// shipped perspectives (RD d7-workbench-shell R6); the perspective system
// (switcher chrome, canned alternates, named user saves) was removed in
// favor of one fixed structure.
//
// -- D:17 R6: this is now the shipped v3 `WorkbenchSessionState` --
// The `.json` file widened from a bare `SerializedDockview` to the whole
// session state, because that is what v3 persists and what every fallback
// path restores:
//   dock          -- left navigator dock + center group ONLY. The right
//                    (ambient) and bottom (terminal) edge groups are
//                    retired; their contents are plain chrome now.
//                    Deliberately NO `hideHeader` field on the left group:
//                    dockview's `fromJSON` rebuilds an edge group from its
//                    id alone, so that flag would be inert here. The
//                    hidden tab header is applied imperatively after every
//                    restore instead (`hideLeftDockTabHeader`, R1).
//   universes     -- planning: the planning board (matching what `dock`
//                    materializes); knowledge: the knowledge board;
//                    factory/agents/code: empty, which renders the
//                    `EmptyWatermark` -- the CORRECT rendering for Agents
//                    (Pinned Decision 5), not an error state.
//   activeUniverse-- planning, matching the dock blob.
//   rightRail     -- activity expanded at the retired right dock's own
//                    300px width, so the re-homed feed opens where users
//                    already had it.
//   drawer        -- 220px, the retired bottom dock's own height.
//
// Authored as frozen, canned JSON applied through the SAME restore path as
// a real save (`layoutPersistence.ts`'s `applyWorkbenchState`) -- never an
// imperative `addPanel` sequence -- so there is one source of truth and one
// code path, and it is StrictMode-safe (the original RD's resolved
// reasoning, still true here). `src/main/index.ts` imports the very same
// `.json` as LayoutStore's injected shipped default.
import standardLayoutJson from './standardLayout.json'
import type { WorkbenchSessionState } from '../../shared/ipc'

/**
 * The canned JSON's `grid.orientation` is a plain string in the `.json`
 * file (JSON has no enum concept); `resolveJsonModule` infers it as the
 * widened `string` type, not dockview's `Orientation` enum.
 *
 * The cast is NARROWED to that one field (D:17 triage, I-7). It used to be
 * a whole-object `as unknown as WorkbenchSessionState`, which silently
 * exempted every OTHER field -- `universes`, `activeUniverse`, `rightRail`,
 * `drawer` -- from checking, while `loadInitialLayout`'s comment described
 * this value as "type-checked". Only `dock` is escaped now, so the rest of
 * the shipped default is genuinely verified by the compiler against
 * `WorkbenchSessionState`, and a typo in a universe record here becomes a
 * build error instead of a runtime fallback.
 */
export const STANDARD_WORKBENCH_STATE: WorkbenchSessionState = {
  ...standardLayoutJson,
  dock: standardLayoutJson.dock as unknown as WorkbenchSessionState['dock'],
  // Narrowed SEPARATELY, and deliberately not folded into a trailing
  // whole-object assertion (triage self-verification): `resolveJsonModule`
  // widens this literal to `string`, and a single outer
  // `as WorkbenchSessionState` would have suppressed exactly this one field
  // while appearing to check the rest. `satisfies` keeps the typo caught --
  // a misspelled universe here would be seeded verbatim, because the
  // fallback path is the one restore path that never runs through
  // `isWorkbenchStateCompatible`.
  activeUniverse: standardLayoutJson.activeUniverse as WorkbenchSessionState['activeUniverse']
} satisfies WorkbenchSessionState

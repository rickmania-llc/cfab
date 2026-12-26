// openDocument -- the SHARED center-document open helper (RD
// d10-knowledge-panels R7, promoted out of `knowledge/openEntity.ts` to the
// workbench so every domain-panel feature shares ONE implementation).
//
// Why this is shared, not per-feature: the "a center document opens in the
// center grid, never an edge dock" rule was first written locally in D:9's
// `TerminalStatusRow.ts`, copied (bug and all) into D:10's `openEntity.ts`,
// and would be copied again by D:11 (planning), D:12 (factory), D:13 (code),
// D:14 (ambient) -- every feature that opens a center document. Each copy is
// a chance to re-derive the placement bug (document lands in the active edge
// dock; empty-grid fallback lands in the dock; ALWAYS_RENDER panels open
// without `renderer:'always'`). Centralizing it here means those features
// call `openDocument(api, {...})` -- binding the `onOpenEntity -> openTab`
// their RDs already reference -- and inherit the fix by construction.
//
// D:17 R2 moved the placement PRIMITIVES themselves into the leaf module
// `centerDocument.ts` (see its header for why) and re-exports them below,
// so every existing importer keeps its import path. This module keeps the
// public entry point, which R3 makes universe-aware.
//
// `params` = identity ONLY (D:7 rule): the panel host re-fetches live data
// from these identity fields on mount/restore; never stuff fetched data here.
import type { DockviewApi } from 'dockview-react'
import { placeCenterDocument, type OpenDocumentOptions } from './centerDocument'
import { fixedOwnerUniverse } from './panelRegistry'
import { getActiveUniverse, switchUniverse } from './universeStore'

export { centerGroupId, centerGroupPanels, isCenterGroup, placeCenterDocument } from './centerDocument'
export type { OpenDocumentOptions } from './centerDocument'

/**
 * Opens (or, if a panel with `id` is already open, activates) a center
 * document panel -- THE entry point every domain uses.
 *
 * Placement, dedupe-by-id, the `navigate` param merge and the
 * `renderer:'always'` policy all live in `placeCenterDocument`
 * (`centerDocument.ts`). THIS function adds D:17 R3's universe routing on
 * top of them:
 *
 * - **Fixed-owner types switch FIRST, then open.** `switchUniverse` is
 *   synchronous, so by the time `placeCenterDocument` runs, the owning
 *   universe is fully materialized -- which means the existing
 *   `getPanel(id)` activate + `navigate` param-merge path works untouched
 *   even for a tab that existed only as a RECORD before the switch (the
 *   switch recreated it; placement then finds and activates it). "Switch
 *   then open in the same tick" is the ordering contract; do not make
 *   either half async.
 * - **Opener-owned types never switch.** They land in the active universe,
 *   which is what makes "a source file opened from a Knowledge code map
 *   stays in Knowledge" true (Pinned Decision 2).
 * - **Dedupe within a universe, never across.** Only one universe is ever
 *   materialized, so `getPanel(id)` can only ever see the active
 *   universe's instance: an opener-owned document already recorded in a
 *   DIFFERENT universe's set therefore opens a fresh instance here, and the
 *   two can never collide in dockview. That is the containment doctrine,
 *   not an oversight.
 *
 * There is deliberately no "open in a background universe without
 * switching" mode (Pinned Decision 1) -- see `runWithoutUniverseSwitch`
 * below, which SKIPS rather than backgrounding, and is for ambient
 * (non-gesture) callers only.
 */
export function openDocument<P extends object>(api: DockviewApi, options: OpenDocumentOptions<P>): void {
  const owner = fixedOwnerUniverse(options.component)
  if (owner && owner !== getActiveUniverse()) {
    if (crossUniversePolicy === 'skip') return
    switchUniverse(api, owner)
  }
  placeCenterDocument(api, options)
}

/**
 * How a cross-universe open behaves for the call currently in flight
 * (D:17 triage, QC W-7). `'switch'` is the default and the only value any
 * user GESTURE ever sees.
 */
let crossUniversePolicy: 'switch' | 'skip' = 'switch'

/**
 * Runs `body` with cross-universe opens SKIPPED instead of switching --
 * for AMBIENT callers, meaning anything that opens a document in response
 * to a background event rather than a user's press.
 *
 * -- Why this exists --
 * Pinned Decision 1 ("cross-universe press auto-switches universes") is
 * about a PRESS. `ActivityFeed`'s FollowMode is the one ambient
 * `openEntity` caller in the renderer, and every entity kind an
 * `activity:entry` can carry maps to a FIXED-owner panel: project ->
 * knowledge, epic/quest/feature -> planning, run -> factory, source-root ->
 * knowledge. Six of six, across three universes, none opener-owned -- so
 * with FollowMode on there was no benign ambient open at all. A background
 * filesystem write evicted the user from whatever universe they were in,
 * and each eviction is a full capture -> close -> recreate that also
 * collapses any side-by-side split, with no undo. The `source-root` case
 * is the sharpest: a user's own source edits ejected them from the Code
 * universe while typing. `WatcherService` stamps the same entityRef on
 * every ancestor topic and broadcasts per coalesced emission, so a single
 * write could do it several times.
 *
 * Skipping, not backgrounding: opening into a non-active universe would
 * need a raw placement that bypasses ownership entirely, which would file
 * the tab into the wrong universe's record on the next capture. FollowMode
 * keeps working exactly as before for targets the active universe already
 * owns.
 *
 * A synchronous bracket is sound here precisely because this whole path is
 * documented as synchronous -- "switch then open in the same tick is the
 * ordering contract; do not make either half async" -- and verified so:
 * `openEntity`, `openDocument`, `centerDocument` and `universeStore`
 * contain no async construct. Same bracket idiom as
 * `saveSuppression.ts`'s burst windows.
 */
export function runWithoutUniverseSwitch(body: () => void): void {
  const previous = crossUniversePolicy
  crossUniversePolicy = 'skip'
  try {
    body()
  } finally {
    crossUniversePolicy = previous
  }
}

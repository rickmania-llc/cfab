// The default workbench state, applied through the same path as a saved one when there is none usable.
// The main process imports the same JSON. The left dock's hidden tab header cannot be expressed there:
// `fromJSON` drops it, so it is applied after every restore.
import standardLayoutJson from './standardLayout.json'
import type { WorkbenchSessionState } from '../../shared/ipc'

/**
 * A JSON import types enum-like strings as `string`. Each such field is cast on its own, so that `satisfies`
 * still checks the rest: this fallback is never run through `isWorkbenchStateCompatible`.
 */
export const STANDARD_WORKBENCH_STATE: WorkbenchSessionState = {
  ...standardLayoutJson,
  dock: standardLayoutJson.dock as unknown as WorkbenchSessionState['dock'],
  activeUniverse: standardLayoutJson.activeUniverse as WorkbenchSessionState['activeUniverse']
} satisfies WorkbenchSessionState

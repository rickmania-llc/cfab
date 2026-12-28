import { useTerminalStore } from '../terminal/terminalStore'

/** Shows a session in the drawer, which is what opening always means in the workbench. */
export function openBot(id: string): void {
  useTerminalStore.getState().openInDrawer(id)
}

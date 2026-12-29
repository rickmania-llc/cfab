import type { EntityRef } from '../../shared/entity'
import type { ProjectFile } from '../../shared/ipc'

export interface Elsewhere {
  entity: (ref: EntityRef) => void
  file: (file: ProjectFile) => void
}

let elsewhere: Elsewhere | null = null

const failed = (error: unknown): void => console.error('[windows] showing it in the workbench failed:', error)

/** For a window without pages: what is opened there goes to the workbench. */
export function openInWorkbench(): void {
  elsewhere = {
    entity: (ref) => void window.cfab.windows.showWork(ref).catch(failed),
    file: (file) => void window.cfab.windows.showFile(file).catch(failed)
  }
}

export function goElsewhere(): Elsewhere | null {
  return elsewhere
}

import type { Above } from '../../shared/bots/openView'
import { usePaletteStore } from '../ambient/paletteStore'
import { isDialogAbove } from '../terminal/modalActive'

/** What is on a covered page does not count: nobody sees it. */
export function whatIsAbove(): Above {
  return {
    dialog: isDialogAbove(),
    menu: document.querySelector('[role="menu"]:not([inert] *)') !== null,
    palette: usePaletteStore.getState().isOpen
  }
}

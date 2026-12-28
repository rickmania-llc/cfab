/** For listeners outside React's modal subtree. A dialog on a page that an open bot covers does not count. */
export function isAgentLaunchModalActive(): boolean {
  return document.querySelector('[data-cfab-modal-active="true"]:not([inert] *)') !== null
}

export function isDialogAbove(): boolean {
  return isAgentLaunchModalActive() || document.querySelector('[role="dialog"][aria-modal="true"]:not([inert] *)') !== null
}

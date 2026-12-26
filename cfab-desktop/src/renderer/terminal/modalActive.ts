/** Shared boundary for global/capture listeners that sit outside React's modal subtree. */
export function isAgentLaunchModalActive(): boolean {
  return document.querySelector('[data-cfab-modal-active="true"]') !== null
}

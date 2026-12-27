// One class on the page's root says that nobody sees the window, so all faces stop with one rule.

function mark(): void {
  document.documentElement.classList.toggle('cfab-window-hidden', document.visibilityState === 'hidden')
}

export function markHiddenWindow(): void {
  document.addEventListener('visibilitychange', mark)
  mark()
}

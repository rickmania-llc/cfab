const WRITING = 'textarea, [contenteditable], [role="textbox"]'

/** A held Enter acts once, except where it writes: its repeats would go on to confirm the dialog that its first press opened. */
export function ignoreHeldEnter(page: Pick<Window, 'addEventListener'> = window): void {
  page.addEventListener('keydown', (event) => {
    if (event.key !== 'Enter' || !event.repeat || (event.target as Element | null)?.closest?.(WRITING)) return
    event.preventDefault()
    event.stopImmediatePropagation()
  }, true)
}

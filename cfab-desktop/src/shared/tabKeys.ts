/** The tab that a key goes to, or null for a key that a list of tabs leaves alone. */
export function tabAfter(key: string, at: string, tabs: readonly string[]): string | null {
  const place = tabs.indexOf(at)
  if (place < 0) return null
  switch (key) {
    case 'ArrowRight': return tabs[(place + 1) % tabs.length]
    case 'ArrowLeft': return tabs.at(place - 1) ?? null
    case 'Home': return tabs[0]
    case 'End': return tabs[tabs.length - 1]
    default: return null
  }
}

/** Opens for the first view of an ID and closes with the last one. */
export function countedViews(open: (id: string) => () => void): (id: string) => () => void {
  const shown = new Map<string, { views: number; close: () => void }>()
  return (id) => {
    const known = shown.get(id) ?? { views: 0, close: open(id) }
    known.views += 1
    shown.set(id, known)
    let isClosed = false
    return () => {
      if (isClosed) return
      isClosed = true
      known.views -= 1
      if (known.views > 0) return
      shown.delete(id)
      known.close()
    }
  }
}

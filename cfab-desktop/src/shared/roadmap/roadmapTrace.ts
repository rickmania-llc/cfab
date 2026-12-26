// What hovering or focusing a graph node highlights: the item, everything it depends on and everything that
// depends on it, hard and soft alike. Siblings through a shared dependency stay out.

import type { RoadmapItem } from '../types/roadmap'

type TraceItem = Pick<RoadmapItem, 'id' | 'depends_on' | 'soft_depends_on'>

function dependencies(item: TraceItem): string[] {
  return [...item.depends_on, ...item.soft_depends_on]
}

/** The items whose hard or soft dependencies name `id`, in stored order. */
export function dependentsOf<T extends TraceItem>(items: readonly T[], id: string): T[] {
  return items.filter((item) => dependencies(item).includes(id))
}

function walk(start: string, next: (id: string) => string[]): Set<string> {
  const seen = new Set<string>([start])
  const queue = [start]
  while (queue.length > 0) {
    for (const id of next(queue.shift() as string)) {
      if (!seen.has(id)) {
        seen.add(id)
        queue.push(id)
      }
    }
  }
  return seen
}

/** The node, its upstream closure and its downstream closure; a visited set ends every walk, so cycles terminate. */
export function traceSet(items: readonly TraceItem[], id: string): Set<string> {
  const byId = new Map(items.map((item) => [item.id, item]))
  const upstream = walk(id, (current) => {
    const item = byId.get(current)
    return item ? dependencies(item) : []
  })
  const downstream = walk(id, (current) => dependentsOf(items, current).map((item) => item.id))
  return new Set([...upstream, ...downstream])
}

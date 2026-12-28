import assert from 'node:assert/strict'
import { knowledgeEntities, planningEntities } from '../../src/shared/paletteEntities'
import type { QueryResultItem } from '../../src/shared/types/cli'
import type { Epic } from '../../src/shared/types/planning'
import type { Definition } from './runner'

const EPIC: Epic = {
  slug: 'store-ops', name: 'Store Ops', status: 'active', description: '', related_projects: [],
  features: [{ slug: 'stock-alerts', name: 'Stock alerts', status: 'dev_frd' }],
  quests: [{ slug: 'shelf-counts', name: 'How shelves are counted', status: 'pending' }]
}
const found = (query: string): string[] => planningEntities([EPIC], query).map(({ id }) => id)
const indexed = (path: string, over: Partial<QueryResultItem> = {}): QueryResultItem => ({
  path, project_id: 'shop', project_path: '', doc_type: 'system', entity_type: null, epic: null, slug: null,
  title: 'Orders', source_path: '', snippet: '', score: 1, ...over
})

export function paletteChecks(): Definition[] {
  return [
    ['the palette finds a feature by a part of its name and opens its page', () => {
      assert.deepEqual(planningEntities([EPIC], 'stock'), [{
        id: 'feature:store-ops/stock-alerts', label: 'Stock alerts', breadcrumb: 'Store Ops › feature',
        ref: { entityType: 'feature', ref: { epic: 'store-ops', feature: 'stock-alerts' } }
      }])
    }],
    ['the palette finds epics and quests, by name or slug and in any case', () => {
      assert.deepEqual(found('STORE'), ['epic:store-ops'])
      assert.deepEqual(found('shelf-c'), ['quest:store-ops/shelf-counts'])
    }],
    ['every word of a palette query must match', () => {
      assert.deepEqual(found('alerts stock'), ['feature:store-ops/stock-alerts'])
      assert.deepEqual(found('stock shelves'), [])
      assert.deepEqual(found('  '), [])
    }],
    ['the palette opens a knowledge document at the path the index gives', () => {
      assert.deepEqual(knowledgeEntities([indexed('projects/shop/systems/orders.md')]), [{
        id: 'entity:projects/shop/systems/orders.md', label: 'Orders', breadcrumb: 'shop › system',
        ref: { entityType: 'system', ref: { project: 'shop', slug: 'orders' } }
      }])
    }],
    ['planning rows of the index are not offered, since they can name what is gone', () => {
      const row = indexed('planning/store-ops/features/gone/feature.json', { entity_type: 'feature', doc_type: 'planning' })
      assert.deepEqual(knowledgeEntities([row]), [])
    }],
    ['planning rows that rank first take no place from the knowledge documents, which are at most 20', () => {
      const planning = Array.from({ length: 25 }, (_, n) => indexed(`planning/e/features/f${n}/feature.json`, { entity_type: 'feature' }))
      const documents = Array.from({ length: 30 }, (_, n) => indexed(`projects/shop/systems/s${n}.md`))
      const rows = knowledgeEntities([...planning, ...documents])
      assert.equal(rows.length, 20)
      assert.equal(rows[0].id, 'entity:projects/shop/systems/s0.md')
    }]
  ]
}

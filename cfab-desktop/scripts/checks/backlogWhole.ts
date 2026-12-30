import assert from 'node:assert/strict'
import { readdirSync, readFileSync } from 'node:fs'
import { join } from 'node:path'
import { DEFAULT_APPEARANCE, resolveAppearanceTokens } from '../../src/shared/appearance'
import { asBacklogCounts, asBacklogProposals, asBacklogTrail, hasProblem } from '../../src/shared/backlogShapes'
import { THEME_LIST } from '../../src/shared/themes'
import type { ThrowawayAccount } from '../throwawayAccount'
import { cfab, fixtureStore } from './realCli'
import type { Definition } from './runner'

const APP = join(import.meta.dirname, '../..')
const ENGINE = join(APP, '../cfab/cfab-cli/cfab_cli')
const read = (...parts: string[]): string => readFileSync(join(...parts), 'utf8')

/** The sources that are here for the backlog in the app and for what goes between it and the plans. */
function newSources(): string[] {
  const inFolder = (folder: string): string[] => readdirSync(folder).filter((name) => /\.(tsx?|css)$/.test(name)).map((name) => join(folder, name))
  const engine = ['accept', 'answer', 'confirm', 'fill_proposal', 'list_reader', 'proposal', 'repo', 'rows', 'trail', 'verdicts'].map((name) => join(ENGINE, `engine/backlog_${name}.py`))
  return [
    ...inFolder(join(APP, 'src/renderer/backlog')), ...inFolder(join(APP, 'src/shared/backlog')), ...engine,
    ...['engine/private_context.py', 'verbs/session_guard.py', 'views/backlog_reader.py', 'verbs/backlog/exchange.py', 'verbs/backlog/planning.py'].map((name) => join(ENGINE, name)),
    ...['main/cli/backlogContract.ts', 'main/cli/backlogVerbs.ts', 'main/ipc/backlogHandlers.ts', 'main/store/backlogReader.ts', 'main/watch/newTrees.ts', 'shared/backlogShapes.ts', 'shared/tabKeys.ts']
      .map((name) => join(APP, 'src', name)),
    join(APP, 'scripts/render-markdown.ts'), join(APP, 'scripts/run-backlog-harness.ts')
  ]
}

function commentsOf(path: string, text: string): string[] {
  const comments = path.endsWith('.py') ? /#[^\n]*|"""[\s\S]*?"""/g : /\/\*[\s\S]*?\*\/|\/\/[^\n]*/g
  return text.match(comments) ?? []
}

type Colour = [number, number, number, number]

function colourOf(text: string): Colour {
  const digits = text.startsWith('#') ? [1, 3, 5].map((at) => Number.parseInt(text.slice(at, at + 2), 16)) : (text.match(/[\d.]+/g) ?? []).map(Number)
  return [digits[0], digits[1], digits[2], digits[3] ?? 1]
}
const over = ([r, g, b, a]: Colour, back: Colour): Colour => [r * a + back[0] * (1 - a), g * a + back[1] * (1 - a), b * a + back[2] * (1 - a), 1]
function light(colour: Colour): number {
  const [r, g, b] = colour.slice(0, 3).map((part) => (part / 255 <= 0.03928 ? part / 255 / 12.92 : ((part / 255 + 0.055) / 1.055) ** 2.4))
  return 0.2126 * r + 0.7152 * g + 0.0722 * b
}
function contrast(front: Colour, back: Colour): number {
  const [high, low] = [light(front), light(back)].sort((one, other) => other - one)
  return (high + 0.05) / (low + 0.05)
}

export function backlogWholeChecks(account: ThrowawayAccount): Definition[] {
  return [
    ["[R16-T6] the app's README names the new harness", () => {
      const text = read(APP, 'README.md')
      assert.match(text, /npm run harness:backlog/)
      assert.match(text.replace(/\s+/g, ' '), /The backlog is read through the CLI/)
    }],
    ['[R16-T8] the fixture store has one of each', () => {
      const store = fixtureStore(account)
      const ask = (...words: string[]): unknown => cfab(account, store, words).answer.data
      const waiting = (asBacklogCounts(ask('backlog', 'counts')) ?? []).flatMap((counts) => (hasProblem(counts) ? [] : counts.proposals.map(({ kind }) => kind)))
      assert.ok(waiting.includes('compare') && waiting.includes('fill'))
      assert.ok(asBacklogProposals(ask('backlog', 'proposals', 'atlas-portal'))?.length)
      const run = asBacklogTrail(ask('backlog', 'trail', '--run', 'run-0150'))
      assert.ok(run?.planned.length && run.seen.length)
      assert.ok((ask('show', 'feature', 'checkout-v2', 'cart-promotions') as { backlog_items: unknown[] }).backlog_items.length > 0)
    }],
    ['[R16-T9] a new colour is there in every theme', () => {
      const css = read(APP, 'src/renderer/backlog/backlog.css')
      const used = [...new Set(css.match(/--cfab-[\w-]+/g))]
      assert.ok(used.length > 10)
      const fallback = read(APP, 'src/renderer/components/shared/tokens.css')
      for (const { slug } of THEME_LIST) {
        const tokens = resolveAppearanceTokens({ ...DEFAULT_APPEARANCE, theme: slug })
        assert.deepEqual(used.filter((name) => !(name in tokens) || !fallback.includes(`${name}:`)), [], slug)
      }
      assert.doesNotMatch(css, /#[0-9a-f]{3,8}\b|\b(rgba?|hsla?)\(/i)
    }],
    ['words are readable in every theme, also on a tint', () => {
      for (const { slug } of THEME_LIST) {
        const tokens = resolveAppearanceTokens({ ...DEFAULT_APPEARANCE, theme: slug }) as Record<string, string>
        const get = (name: string): Colour => colourOf(tokens[`--cfab-${name}`])
        const page = get('background')
        const plain = ['background', 'card', 'sidebar', 'surface-inset'].map((name) => [name, over(get(name), page)] as const)
        const marked = over([...get('primary').slice(0, 3), 0.18] as Colour, page)
        const tints = ['error', 'warning', 'waiting', 'active', 'planning', 'success', 'neutral'].map((name) => [name, over(get(`status-${name}-bg`), page)] as const)
        const codeLine = over(get('status-error-bg'), over(get('surface-inset'), page))
        const uses = [
          ...[...plain, ...tints, ['muted', get('muted')] as const].map(([name, back]) => ['text-strong', name, back] as const),
          ...['text-quiet', 'text-link', 'text-error'].flatMap((front) => plain.map(([name, back]) => [front, name, back] as const)),
          ...['text-strong', 'text-quiet'].map((front) => [front, 'marked', marked] as const), ['text-strong', 'marked code line', codeLine] as const, ['on-primary', 'primary', get('primary')] as const
        ]
        assert.deepEqual(uses.filter(([front, , back]) => contrast(get(front), back) < 4.5).map(([front, name, back]) => `${front} on ${name}: ${contrast(get(front), back).toFixed(1)}`), [], slug)
      }
    }],
    ['[R16-T10] no number of a requirement stands in the new sources', () => {
      const found = newSources().flatMap((path) => commentsOf(path, read(path)).filter((comment) => /\bBP-\d|\b[RD]\d{1,2}\b|\b[RDM]-\d+\b/.test(comment)).map((comment) => `${path}: ${comment}`))
      assert.deepEqual(found, [])
    }]
  ]
}

import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { parseCssColor, relativeLuminance } from '../../src/shared/color'
import { botTooltip, faceLabel } from '../../src/shared/bots/botText'
import {
  eyesOf, faceMoves, faceShapes, markOf, outlineColour, outlineShape, paintColour, paintStyle, THEME_SHARES, type FacePart,
  type FaceShape, type Ground, type Paint
} from '../../src/shared/bots/faceParts'
import { THEMES, type ThemeSlug } from '../../src/shared/themes'
import type { BotJob, BotLook, BotNeed, BotStep } from '../../src/shared/ipc'
import { DESKTOP_ROOT } from './fixtures'
import type { Definition } from './runner'

interface Drawing { job: BotJob; look: BotLook; shapes: Record<string, string>[] }

const DRAWINGS = JSON.parse(readFileSync(join(DESKTOP_ROOT, 'fixtures/bots/drawings.json'), 'utf8')) as Drawing[]
const JOBS: BotJob[] = ['planner', 'knowledge', 'index', 'factory', 'review']
const LOOKS: BotLook[] = ['working', 'waiting', 'resting', 'stopped', 'ended', 'not-connected']
const SLUGS = Object.keys(THEMES) as ThemeSlug[]

/** The colours that the drawings paint for their black page, by the names the parts give them. */
const DRAWN: Record<string, string> = {
  '@ground': '#0a0a0a', '@side': '#3f3f46', '@hollow': '#27272a', '@filled': '#52525b', '@trim': '#52525b',
  '@line': '#71717a', '@screen': '#18181b', '@eye': '#a1a1aa', '@sleep': '#d4d4d8'
}

function plain(value: string): string {
  return value.replace(/\d+\.\d+/g, (number) => String(Number(number)))
}

/** A shape by the names of SVG, with numbers written one way. */
function asDrawn(shape: FaceShape): Record<string, string> {
  const colour = (paint?: Paint): string | undefined => paint && (DRAWN[paint] ?? paint)
  const all: Record<string, string | number | undefined> = {
    tag: shape.tag, ...shape.at, fill: colour(shape.fill), stroke: colour(shape.stroke), 'stroke-width': shape.strokeWidth,
    'stroke-dasharray': shape.dash, 'stroke-linecap': shape.roundCap ? 'round' : undefined,
    'stroke-linejoin': shape.roundJoin ? 'round' : undefined
  }
  return Object.fromEntries(Object.entries(all).filter(([, value]) => value !== undefined).map(([key, value]) => [key, plain(String(value))]))
}

function drawn(shape: Record<string, string>): Record<string, string> {
  return Object.fromEntries(Object.entries(shape).filter(([key, value]) => key !== 'group' && !(key === 'fill' && value === 'none'))
    .map(([key, value]) => [key, plain(value)]))
}

function parts(job: BotJob | null, look: BotLook, part: FacePart): FaceShape[] {
  return faceShapes(job, look).filter((shape) => shape.part === part)
}

function contrast(one: string, other: string): number {
  const [light, dark] = [one, other].map((colour) => relativeLuminance(parseCssColor(colour)!)).sort((a, b) => b - a)
  return (light + 0.05) / (dark + 0.05)
}

/** The grounds faces stand on: a card, which the strip has the colour of, and the page. */
function groundsOf(slug: ThemeSlug): Ground[] {
  const { background, foreground, card } = THEMES[slug].colors
  return [card, background].map((ground) => ({ background, foreground, ground }))
}

function widthAndHeight(shape: FaceShape): [number, number] {
  const numbers = String(shape.at.d).match(/-?[\d.]+/g)!.map(Number)
  const extent = (offset: number): number => {
    const values = numbers.filter((_, index) => index % 2 === offset)
    return Math.max(...values) - Math.min(...values)
  }
  return [extent(0), extent(1)]
}

export function faceChecks(): Definition[] {
  return [
    ['[R17-T1] the parts give the thirty drawings again', () => {
      for (const { job, look, shapes } of DRAWINGS) {
        assert.deepEqual(faceShapes(job, look).map(asDrawn), shapes.map(drawn), `${job}, ${look}`)
      }
    }],
    ['[R17-T2] the fixture holds all thirty drawings, so none is left out silently', () => {
      const wanted = JOBS.flatMap((job) => LOOKS.map((look) => `${job} ${look}`)).sort()
      assert.equal(DRAWINGS.length, 30)
      assert.deepEqual(DRAWINGS.map(({ job, look }) => `${job} ${look}`).sort(), wanted)
    }],
    ['[R17-T3] thirty-six faces are all different without colour', () => {
      const faces = [...JOBS, null].flatMap((job) => LOOKS.map((look) => JSON.stringify(
        faceShapes(job, look).map((shape) => ({ ...shape, fill: Boolean(shape.fill), stroke: Boolean(shape.stroke) })))))
      assert.equal(new Set(faces).size, 36)
    }],
    ['[R17-T4] each look has its eyes and its mark', () => {
      assert.deepEqual(LOOKS.map(eyesOf), ['looking', 'wide', 'closed', 'crossed', 'flat', 'crossed'])
      assert.deepEqual(LOOKS.map(markOf), [null, 'question', 'sleep', 'exclamation', null, null])
      assert.deepEqual(LOOKS.map((look) => parts('factory', look, 'mark').length), [0, 3, 1, 3, 0, 0])
    }],
    ['[R17-T5] the last two looks are grey and the others have the job\'s colours', () => {
      const heads = LOOKS.map((look) => parts('planner', look, 'head')[0])
      assert.deepEqual(heads.slice(0, 4).map((head) => [head.fill, head.dash]), Array(4).fill(['#5b9bf5', undefined]))
      const [ended, apart] = heads.slice(4)
      assert.deepEqual([ended.fill, ended.stroke, ended.dash], ['@hollow', '@line', undefined])
      assert.deepEqual([apart.fill, apart.stroke, apart.dash], ['@filled', '@line', '4 3'])
    }],
    ['[R17-T6] the planner\'s antenna is lit only while it works or waits', () => {
      const lamps = LOOKS.map((look) => parts('planner', look, 'antenna')[1].fill)
      assert.deepEqual(lamps.map((lamp) => lamp === '#ffd34d'), [true, true, false, false, false, false])
    }],
    ['a finished bot is awake with a tick, and a resting one sleeps', () => {
      const [finished, resting] = (['finished', 'resting'] as const).map((look) => [eyesOf(look), markOf(look)])
      assert.deepEqual([finished, resting], [['looking', 'done'], ['closed', 'sleep']])
      assert.equal(parts('planner', 'finished', 'mark').length, 2)
    }],
    ['[R17-T7] a bot without a job has the planner\'s head without the antenna, in sand', () => {
      const shape = ({ tag, at }: FaceShape): unknown => ({ tag, at })
      const planner = faceShapes('planner', 'working').filter((each) => each.part !== 'antenna')
      assert.deepEqual(faceShapes(null, 'working').map(shape), planner.map(shape))
      assert.equal(parts(null, 'working', 'head')[0].fill, '#cdb394')
      assert.deepEqual(parts(null, 'working', 'ears').map((ear) => ear.fill), ['#a58a69', '#a58a69'])
    }],
    ['[R17-T8] the crossed eyes are smaller when a bot is not connected', () => {
      const [stopped, apart] = (['stopped', 'not-connected'] as const).map((look) => parts('planner', look, 'eyes').map(widthAndHeight))
      assert.equal(stopped.length, 2)
      stopped.forEach(([width, height], index) => {
        assert.ok(apart[index][0] < width && apart[index][1] < height)
      })
    }],
    ['[R17-T9] the grey sets can be seen in every theme', () => {
      assert.equal(SLUGS.length, 7)
      for (const slug of SLUGS) {
        for (const on of groundsOf(slug)) {
          const greys: Paint[] = [
            parts('planner', 'ended', 'head')[0].stroke!, parts('planner', 'not-connected', 'head')[0].fill!,
            parts('planner', 'resting', 'mark')[0].stroke!
          ]
          for (const grey of greys) {
            const found = contrast(paintColour(grey, on), on.ground)
            assert.ok(found >= 1.5, `${grey} in ${slug} on ${on.ground}: ${found.toFixed(2)}`)
          }
        }
      }
    }],
    ['[R17-T10] the gap has the colour of the ground, and what lies around it stands out', () => {
      for (const slug of SLUGS) {
        const theme = THEMES[slug]
        for (const on of groundsOf(slug)) {
          assert.equal(paintColour('@ground', on), on.ground)
          for (const job of [...JOBS, null]) {
            const head = parts(job, 'waiting', 'head')[0].fill!
            const edge = outlineColour(head, theme.type) ?? head
            assert.ok(contrast(edge, on.ground) >= 1.5, `${job} in ${slug}`)
          }
        }
      }
    }],
    ['[R17-T11] only light themes give the job\'s shapes a darker outline', () => {
      const head = parts('planner', 'working', 'head')[0]
      for (const slug of ['github-light', 'solarized-light'] as const) {
        const outline = outlineColour(head.fill!, THEMES[slug].type)
        assert.ok(outline && relativeLuminance(parseCssColor(outline)!) < relativeLuminance(parseCssColor(head.fill!)!))
      }
      assert.equal(outlineColour(head.fill!, THEMES.obsidian.type), null)
      assert.ok(outlineShape(head)!.shape.strokeWidth! <= 2)
    }],
    ['[R17-T12] the label has job and look', () => {
      assert.deepEqual([faceLabel('planner', 'working'), faceLabel('review', 'resting'), faceLabel('knowledge', 'not-connected')],
        ['Planner bot, working', 'Review bot, resting', 'Knowledge bot, not connected'])
    }],
    ['[R17-T13] the label has the reason of a wait', () => {
      assert.equal(faceLabel('factory', 'waiting', 'permission'), 'Factory bot, waiting for you: permission')
    }],
    ['[R17-T14] the label of a bot without a job says so', () => {
      const label = faceLabel(null, 'resting')
      assert.ok(label.startsWith('Bot without a job yet') && label.includes('resting'), label)
    }],
    ['[R17-T15] the tooltip has the record\'s own word and time', () => {
      const tooltip = botTooltip({ name: 'Cart bot', state: 'idle', since: Date.parse('2026-12-26T10:42:00Z') }, Date.parse('2026-12-26T16:00:00Z'), 'UTC')
      assert.ok(tooltip.includes('Cart bot') && tooltip.includes('idle since 10:42'), tooltip)
      assert.ok(!tooltip.includes('Resting'))
    }],
    ['the tooltip of a waiting bot says what it was doing', () => {
      const since = Date.parse('2026-12-26T10:42:00Z')
      const over = (need: BotNeed, step: BotStep | null = 'rd'): string =>
        botTooltip({ name: 'Cart bot', state: 'idle', since, look: 'waiting', need, step }, since, 'UTC')
      assert.deepEqual([over('stopped-turn'), over('stopped-turn', null), over('permission'), over('quiet')], [
        'Cart bot: Waiting for you since 10:42. It stopped while writing the RD.', 'Cart bot: Waiting for you since 10:42. It stopped.',
        'Cart bot: Waiting for you since 10:42. Asks for permission.', 'Cart bot: May be waiting for you since 10:42'
      ])
    }],
    ['[R17-T16] a face moves only from 30 px on', () => {
      assert.deepEqual([24, 29, 30, 50].map((size) => faceMoves('working', size, false, false)), [false, false, true, true])
    }],
    ['[R17-T17] nothing moves with reduced motion, in a hidden window, or in a look that has no movement', () => {
      assert.equal(faceMoves('working', 50, true, false), false)
      assert.equal(faceMoves('working', 50, false, true), false)
      for (const look of ['resting', 'stopped', 'ended', 'not-connected'] as const) assert.equal(faceMoves(look, 50, false, false), false, look)
    }],
    ['the style of a colour has the shares that the checks measure', () => {
      assert.equal(paintStyle('@line'), `color-mix(in srgb, var(--cfab-foreground) ${THEME_SHARES.line * 100}%, var(--cfab-background))`)
      const styles = readFileSync(join(DESKTOP_ROOT, 'src/renderer/bots/bots.css'), 'utf8')
      assert.match(styles, /prefers-reduced-motion/)
      assert.match(styles, /\.cfab-window-hidden \.cfab-bot-face__scan/)
    }]
  ]
}

// The drawings of the bots as data: six heads, five kinds of eyes and three marks, on a field of 64 by 64.

import type { BotJob, BotLook } from '../ipc'
import { parseCssColor } from '../color'

/** Colours that follow the theme. All others are fixed: they are the bot's identity. */
export type ThemePaint = 'ground' | 'side' | 'hollow' | 'filled' | 'trim' | 'line' | 'screen' | 'eye' | 'sleep'
export type Paint = `#${string}` | `@${ThemePaint}`
export type FacePart = 'antenna' | 'ears' | 'head' | 'hat' | 'screen' | 'eyes' | 'mark'
export type EyeKind = 'looking' | 'wide' | 'closed' | 'crossed' | 'flat'
export type MarkKind = 'question' | 'done' | 'sleep' | 'exclamation'

export interface FaceShape {
  part: FacePart
  tag: 'path' | 'rect' | 'circle'
  /** The numbers of the shape, by the names that SVG gives them. */
  at: Record<string, number | string>
  fill?: Paint
  stroke?: Paint
  strokeWidth?: number
  dash?: string
  roundCap?: boolean
  roundJoin?: boolean
}

/** How much of the theme's text colour is mixed into its background colour. */
export const THEME_SHARES: Record<Exclude<ThemePaint, 'ground'>, number> = {
  screen: 0.06,
  hollow: 0.12,
  side: 0.22,
  trim: 0.3,
  filled: 0.36,
  line: 0.43,
  eye: 0.63,
  sleep: 0.84
}

interface JobColours {
  head: Paint
  side: Paint
  hat: Paint
  trim: Paint
  /** What is lit or shines: the antenna, the tassel. */
  light: Paint
  line: Paint
}

interface Head {
  colours: JobColours
  shapes: (colours: JobColours, isLit: boolean) => FaceShape[]
  eyes: { left: number; right: number; y: number }
}

const EARS = [6, 51]

function ears(side: Paint): FaceShape[] {
  return EARS.map((x) => ({ part: 'ears', tag: 'rect', at: { x, y: 32, width: 7, height: 12, rx: 3 }, fill: side }))
}

function box(rx: number, fill: Paint): FaceShape {
  return { part: 'head', tag: 'rect', at: { x: 11, y: 20, width: 42, height: 36, rx }, fill }
}

function visor(y: number): FaceShape {
  return { part: 'screen', tag: 'rect', at: { x: 16.5, y, width: 31, height: 18, rx: 9 }, fill: SCREEN }
}

const SCREEN: Paint = '#0b1020'
const LAMP: Paint = '#ffd34d'
const EYES_APART = { left: 25.5, right: 38.5 }

const PLANNER_EYES = { ...EYES_APART, y: 37.5 }

const HEADS: Record<BotJob | 'plain', Head> = {
  planner: {
    colours: { head: '#5b9bf5', side: '#3f7fdc', hat: '#3f7fdc', trim: '#3f7fdc', light: LAMP, line: '#3f7fdc' },
    shapes: (colours, isLit) => [
      { part: 'antenna', tag: 'path', at: { d: 'M32 21 V12' }, stroke: colours.side, strokeWidth: 3, roundCap: true },
      { part: 'antenna', tag: 'circle', at: { cx: 32, cy: 9, r: 4.5 }, fill: isLit ? colours.light : colours.side },
      ...ears(colours.side),
      box(12, colours.head),
      visor(28.5)
    ],
    eyes: PLANNER_EYES
  },
  knowledge: {
    colours: { head: '#b98af2', side: '#9566d6', hat: '#6d3fb8', trim: '#6d3fb8', light: LAMP, line: '#f3e8ff' },
    shapes: (colours) => [
      ...ears(colours.side),
      box(18, colours.head),
      { part: 'hat', tag: 'path', at: { d: 'M32 6 L57 16 L32 26 L7 16 Z' }, fill: colours.hat, stroke: '@ground', strokeWidth: 1.5, roundJoin: true },
      { part: 'hat', tag: 'path', at: { d: 'M52 18 V28' }, stroke: colours.light, strokeWidth: 2.4, roundCap: true },
      { part: 'screen', tag: 'path', at: { d: 'M29 39 H35' }, stroke: colours.line, strokeWidth: 2.5 },
      ...[22.5, 41.5].map((cx): FaceShape => (
        { part: 'screen', tag: 'circle', at: { cx, cy: 39, r: 7.6 }, fill: SCREEN, stroke: colours.line, strokeWidth: 2.4 }
      ))
    ],
    eyes: { left: 22.5, right: 41.5, y: 39 }
  },
  index: {
    colours: { head: '#4fc878', side: '#35a75d', hat: '#35a75d', trim: '#35a75d', light: '#4fc878', line: '#4fc878' },
    shapes: (colours) => [
      { part: 'antenna', tag: 'path', at: { d: 'M24 22 L17 11 M40 22 L47 11' }, stroke: colours.side, strokeWidth: 3, roundCap: true },
      ...[16, 48].map((cx): FaceShape => ({ part: 'antenna', tag: 'circle', at: { cx, cy: 9.5, r: 3.6 }, fill: colours.head })),
      {
        part: 'head', tag: 'path', at: { d: 'M22 20 H42 L55 38 L42 56 H22 L9 38 Z' }, fill: colours.head, stroke: colours.head,
        strokeWidth: 4, roundJoin: true
      },
      visor(29)
    ],
    eyes: { ...EYES_APART, y: 38 }
  },
  factory: {
    colours: { head: '#8b97a8', side: '#6b7789', hat: '#ffc93c', trim: '#f0b01f', light: LAMP, line: '#6b7789' },
    shapes: (colours) => [
      ...ears(colours.side),
      box(10, colours.head),
      { part: 'hat', tag: 'path', at: { d: 'M14 24 A18 17 0 0 1 50 24 Z' }, fill: colours.hat },
      { part: 'hat', tag: 'rect', at: { x: 28.5, y: 5, width: 7, height: 17, rx: 3.5 }, fill: colours.trim },
      { part: 'hat', tag: 'rect', at: { x: 8, y: 21.5, width: 48, height: 5.5, rx: 2.75 }, fill: colours.trim },
      visor(30)
    ],
    eyes: { ...EYES_APART, y: 39 }
  },
  review: {
    colours: { head: '#3fcbb0', side: '#29a98f', hat: '#29a98f', trim: '#29a98f', light: LAMP, line: '#29a98f' },
    shapes: (colours) => [
      ...ears(colours.side),
      { part: 'head', tag: 'path', at: { d: 'M14 16 Q32 21 50 16 Q53 16 53 20 V36 Q52 51 32 60 Q12 51 11 36 V20 Q11 16 14 16 Z' }, fill: colours.head },
      visor(25)
    ],
    eyes: { ...EYES_APART, y: 34 }
  },
  plain: {
    colours: { head: '#cdb394', side: '#a58a69', hat: '#a58a69', trim: '#a58a69', light: LAMP, line: '#a58a69' },
    shapes: (colours) => [...ears(colours.side), box(12, colours.head), visor(28.5)],
    eyes: PLANNER_EYES
  }
}

const LOOKS: Record<BotLook, { eyes: EyeKind; mark: MarkKind | null; isGrey: boolean }> = {
  working: { eyes: 'looking', mark: null, isGrey: false },
  waiting: { eyes: 'wide', mark: 'question', isGrey: false },
  finished: { eyes: 'looking', mark: 'done', isGrey: false },
  resting: { eyes: 'closed', mark: 'sleep', isGrey: false },
  stopped: { eyes: 'crossed', mark: 'exclamation', isGrey: false },
  ended: { eyes: 'flat', mark: null, isGrey: true },
  'not-connected': { eyes: 'crossed', mark: null, isGrey: true }
}

export function eyesOf(look: BotLook): EyeKind {
  return LOOKS[look].eyes
}

export function markOf(look: BotLook): MarkKind | null {
  return LOOKS[look].mark
}

function eye(kind: EyeKind, x: number, y: number, isSmall: boolean): FaceShape {
  const colour: Paint = isSmall || kind === 'flat' ? '@eye' : '#ffffff'
  const line = (d: string, strokeWidth = 2.6): FaceShape => (
    { part: 'eyes', tag: 'path', at: { d }, stroke: colour, strokeWidth, roundCap: true }
  )
  switch (kind) {
    case 'looking':
      return { part: 'eyes', tag: 'circle', at: { cx: x, cy: y, r: 3.7 }, fill: colour }
    case 'wide':
      return { part: 'eyes', tag: 'circle', at: { cx: x, cy: y - 1, r: 4.6 }, fill: colour }
    case 'closed':
      return line(`M${x - 4} ${y - 0.5} Q${x} ${y + 3.5} ${x + 4} ${y - 0.5}`)
    case 'flat':
      return line(`M${x - 3.5} ${y} H${x + 3.5}`)
    case 'crossed': {
      const reach = isSmall ? 2.8 : 3
      const [left, right, top, bottom] = [x - reach, x + reach, y - reach, y + reach].map((each) => Number(each.toFixed(1)))
      return line(`M${left} ${top} L${right} ${bottom} M${right} ${top} L${left} ${bottom}`, isSmall ? 2.4 : 2.6)
    }
  }
}

const INK: Paint = '#0a0a0a'

const MARKS: Record<MarkKind, FaceShape[]> = {
  question: [
    { part: 'mark', tag: 'circle', at: { cx: 53, cy: 12, r: 11 }, fill: '#f97315', stroke: '@ground', strokeWidth: 2.5 },
    {
      part: 'mark', tag: 'path', at: { d: 'M49.8 9.3 Q50 6 53.2 6 Q56.4 6.1 56.4 9 Q56.3 11 53.2 12.6 V13.6' }, stroke: INK,
      strokeWidth: 2.6, roundCap: true
    },
    { part: 'mark', tag: 'circle', at: { cx: 53.2, cy: 17.6, r: 1.7 }, fill: INK }
  ],
  done: [
    { part: 'mark', tag: 'circle', at: { cx: 53, cy: 12, r: 11 }, fill: '#22c55e', stroke: '@ground', strokeWidth: 2.5 },
    { part: 'mark', tag: 'path', at: { d: 'M47.8 12.4 L51.6 16 L58.2 8.4' }, stroke: INK, strokeWidth: 2.8, roundCap: true, roundJoin: true }
  ],
  sleep: [
    { part: 'mark', tag: 'path', at: { d: 'M50 5 H57 L50 13 H57' }, stroke: '@sleep', strokeWidth: 2.4, roundCap: true, roundJoin: true }
  ],
  exclamation: [
    { part: 'mark', tag: 'circle', at: { cx: 53, cy: 12, r: 11 }, fill: '#ef4444', stroke: '@ground', strokeWidth: 2.5 },
    { part: 'mark', tag: 'path', at: { d: 'M53 6.5 V12.5' }, stroke: '#ffffff', strokeWidth: 3, roundCap: true },
    { part: 'mark', tag: 'circle', at: { cx: 53, cy: 17.2, r: 1.8 }, fill: '#ffffff' }
  ]
}

function greyColours(look: BotLook): JobColours {
  return { head: look === 'ended' ? '@hollow' : '@filled', side: '@side', hat: '@side', trim: '@trim', light: '@line', line: '@line' }
}

/** A grey head keeps its shape and gets a line around it, broken when the bot is not connected. */
function greyShape(shape: FaceShape, look: BotLook): FaceShape {
  if (shape.part === 'screen') return shape.fill ? { ...shape, fill: '@screen' } : shape
  if (shape.part !== 'head') return shape
  const isOutlined = shape.strokeWidth !== undefined
  return {
    ...shape,
    stroke: '@line',
    strokeWidth: shape.strokeWidth ?? 2,
    // The index bot's thick line is part of its shape, so its drawing is not broken.
    dash: look === 'not-connected' && !isOutlined ? '4 3' : undefined
  }
}

export function faceShapes(job: BotJob | null, look: BotLook): FaceShape[] {
  const head = HEADS[job ?? 'plain']
  const { eyes, mark, isGrey } = LOOKS[look]
  const isLit = look === 'working' || look === 'waiting'
  const shapes = head.shapes(isGrey ? greyColours(look) : head.colours, isLit)
  return [
    ...(isGrey ? shapes.map((shape) => greyShape(shape, look)) : shapes),
    ...[head.eyes.left, head.eyes.right].map((x) => eye(eyes, x, head.eyes.y, isGrey && eyes === 'crossed')),
    ...(mark ? MARKS[mark] : [])
  ]
}

export function isThemePaint(paint: Paint): paint is `@${ThemePaint}` {
  return paint.startsWith('@')
}

/** The style of a colour; the gap takes the colour of what the face stands on. */
export function paintStyle(paint: Paint): string {
  if (!isThemePaint(paint)) return paint
  const name = paint.slice(1) as ThemePaint
  if (name === 'ground') return 'var(--cfab-bot-gap, var(--cfab-card))'
  return `color-mix(in srgb, var(--cfab-foreground) ${Math.round(THEME_SHARES[name] * 100)}%, var(--cfab-background))`
}

export interface Ground {
  background: string
  foreground: string
  /** What the face stands on. */
  ground: string
}

function mixed(over: string, share: number, below: string): string {
  const [one, other] = [parseCssColor(over), parseCssColor(below)]
  if (!one || !other) return below
  const channel = (key: 'r' | 'g' | 'b'): string =>
    Math.round(one[key] * share + other[key] * (1 - share)).toString(16).padStart(2, '0')
  return `#${channel('r')}${channel('g')}${channel('b')}`
}

/** The colour that the style of *paint* comes to in a theme. */
export function paintColour(paint: Paint, { background, foreground, ground }: Ground): string {
  if (!isThemePaint(paint)) return paint
  const name = paint.slice(1) as ThemePaint
  return name === 'ground' ? ground : mixed(foreground, THEME_SHARES[name], background)
}

/** How much black a darker outline has. */
const OUTLINE_SHARE = 35
const OUTLINE_WIDTH = 1.6

/** In a light theme the colours of a job need an edge; in a dark one they stand out by themselves. */
export function outlineStyle(paint: Paint, theme: 'light' | 'dark'): string | null {
  if (theme === 'dark' || isThemePaint(paint)) return null
  return `color-mix(in srgb, #000000 ${OUTLINE_SHARE}%, ${paint})`
}

export function outlineColour(paint: Paint, theme: 'light' | 'dark'): string | null {
  return outlineStyle(paint, theme) && mixed('#000000', OUTLINE_SHARE / 100, paint)
}

/** The shape to draw below *shape* for its outline, or null where a drawing has none. */
export function outlineShape(shape: FaceShape): { shape: FaceShape; paint: Paint } | null {
  const paint = shape.fill ?? shape.stroke
  if (!paint || isThemePaint(paint) || ['screen', 'eyes', 'mark'].includes(shape.part) || shape.stroke === '@ground') return null
  return { paint, shape: { ...shape, fill: undefined, strokeWidth: (shape.strokeWidth ?? 0) + OUTLINE_WIDTH, roundJoin: true } }
}

const MOVES_FROM = 30

/** Small faces stand still: there the movement would only flicker. */
export function faceMoves(look: BotLook, size: number, isReduced: boolean, isHidden: boolean): boolean {
  return (look === 'working' || look === 'waiting') && size >= MOVES_FROM && !isReduced && !isHidden
}

import { createElement, useId, type CSSProperties, type ReactElement } from 'react'
import type { BotJob, BotLook, BotNeed } from '../../shared/ipc'
import { faceLabel } from '../../shared/bots/botText'
import { faceMoves, faceShapes, outlineShape, outlineStyle, paintStyle, type FaceShape } from '../../shared/bots/faceParts'
import { AGENT_TYPE_ICONS } from '../terminal/agentTypeIcon'
import './bots.css'

export interface BotFaceProps {
  job: BotJob | null
  look: BotLook
  size: number
  need?: BotNeed | null
  /** For a face inside a button that says all of it already. */
  isHidden?: boolean
}

function draw(shape: FaceShape, key: string, stroke = shape.stroke && paintStyle(shape.stroke)): ReactElement {
  const style: CSSProperties = { fill: shape.fill ? paintStyle(shape.fill) : 'none', stroke }
  return createElement(shape.tag, {
    key,
    ...shape.at,
    style,
    strokeWidth: shape.strokeWidth,
    strokeDasharray: shape.dash,
    strokeLinecap: shape.roundCap ? 'round' : undefined,
    strokeLinejoin: shape.roundJoin ? 'round' : undefined
  })
}

/** Every shape with the outline that only a light theme shows. */
function drawAll(shapes: FaceShape[], prefix: string): ReactElement[] {
  return shapes.flatMap((shape, index) => {
    const outline = outlineShape(shape)
    const colour = outline && outlineStyle(outline.paint, 'light')
    return [
      ...(outline && colour ? [draw(outline.shape, `${prefix}-o${index}`, `light-dark(${colour}, transparent)`)] : []),
      draw(shape, `${prefix}-${index}`)
    ]
  })
}

export function BotFace({ job, look, size, need = null, isHidden = false }: BotFaceProps) {
  const id = useId()
  const shapes = faceShapes(job, look)
  // Reduced motion and hidden windows are the style sheet's: one rule for all faces, not a listener for each.
  const moves = faceMoves(look, size, false, false)
  const of = (part: 'eyes' | 'mark'): FaceShape[] => shapes.filter((shape) => shape.part === part)
  return (
    <svg
      className="cfab-bot-face"
      role={isHidden ? undefined : 'img'}
      aria-hidden={isHidden || undefined}
      aria-label={isHidden ? undefined : faceLabel(job, look, need)}
      width={size}
      height={size}
      viewBox="0 0 64 64"
    >
      {drawAll(shapes.filter((shape) => shape.part !== 'eyes' && shape.part !== 'mark'), id)}
      <g className={moves && look === 'working' ? 'cfab-bot-face__scan' : undefined}>{drawAll(of('eyes'), `${id}-e`)}</g>
      <g className={moves && look === 'waiting' ? 'cfab-bot-face__nudge' : undefined}>{drawAll(of('mark'), `${id}-m`)}</g>
    </svg>
  )
}

/** A shell has no face, but it asks with the same mark. For inside a button that says all of it already. */
export function ShellFace({ look, size }: { look: BotLook; size: number }) {
  const id = useId()
  const marks = look === 'waiting' ? faceShapes(null, look).filter((shape) => shape.part === 'mark') : []
  const ShellIcon = AGENT_TYPE_ICONS.shell
  return (
    <svg className="cfab-bot-face" aria-hidden width={size} height={size} viewBox="0 0 64 64">
      <ShellIcon x={13} y={13} size={38} />
      <g className={faceMoves(look, size, false, false) ? 'cfab-bot-face__nudge' : undefined}>{drawAll(marks, id)}</g>
    </svg>
  )
}

export default BotFace

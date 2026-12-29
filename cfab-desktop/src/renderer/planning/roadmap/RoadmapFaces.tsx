import type { KeyboardEvent } from 'react'
import type { SessionInfo } from '../../../shared/ipc'
import { stripLabel } from '../../../shared/bots/botText'
import { NODE_FACES, NODE_FACE_SIZE, botsOn, facesOf, type Work } from '../../../shared/bots/botWork'
import { NODE_W, type LayoutNode } from '../../../shared/roadmap/roadmapLayout'
import { BotFace } from '../../bots/BotFace'
import { clickOnWork } from '../../bots/botCardStore'
import { tooltipOf } from '../../bots/tooltip'

const STEP = NODE_FACE_SIZE + 4
const MORE_W = 18

export interface RoadmapFacesProps {
  bots: readonly SessionInfo[]
  node: LayoutNode
  work: Work
}

/** The faces on the upper edge of a node. They stand after it, because the node is a button and cannot hold others. */
export function RoadmapFaces({ bots, node, work }: RoadmapFacesProps) {
  const { faces, more } = facesOf(botsOn(bots, work), NODE_FACES)
  if (faces.length === 0) return null
  const left = node.x + NODE_W - faces.length * STEP - (more ? MORE_W : 0)
  return (
    <g className="cfab-roadmap-faces" transform={`translate(${left} ${node.y - NODE_FACE_SIZE / 2 - 2})`}>
      {faces.map((bot, at) => (
        <g
          key={bot.id}
          role="button"
          tabIndex={0}
          aria-label={stripLabel(bot)}
          data-bot-face={bot.id}
          className="cfab-roadmap-faces__bot"
          transform={`translate(${at * STEP} 0)`}
          onClick={(event) => clickOnWork(bot, work, event.currentTarget)}
          onKeyDown={(event: KeyboardEvent<SVGGElement>) => {
            if (event.key !== 'Enter' && event.key !== ' ') return
            event.preventDefault()
            clickOnWork(bot, work, event.currentTarget)
          }}
        >
          <title>{tooltipOf(bot)}</title>
          <rect width={NODE_FACE_SIZE} height={NODE_FACE_SIZE} rx={4} className="cfab-roadmap-faces__ground" />
          <BotFace job={bot.job} look={bot.look} need={bot.need} size={NODE_FACE_SIZE} isHidden />
        </g>
      ))}
      {more && <text x={faces.length * STEP} y={13} className="cfab-roadmap-faces__more">{more}</text>}
    </g>
  )
}

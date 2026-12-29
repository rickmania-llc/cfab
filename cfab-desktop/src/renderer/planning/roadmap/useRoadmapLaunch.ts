import { useCallback } from 'react'
import { toastCliError } from '../../components/shared'
import { useSendBot } from '../../bots/useSendBot'
import { roadmapLaunch, type RoadmapAction } from '../../../shared/roadmap/roadmapActions'

/** Stages a roadmap action in the planner launch dialog; an action whose ids fail their rules stages nothing. */
export function useRoadmapLaunch(): (action: RoadmapAction) => void {
  const sendBot = useSendBot()
  return useCallback((action: RoadmapAction) => {
    const launch = roadmapLaunch(action)
    if (!launch) return
    void sendBot(launch).catch((err: unknown) =>
      toastCliError({ message: err instanceof Error ? err.message : String(err) })
    )
  }, [sendBot])
}

import { useCallback } from 'react'
import { toastCliError } from '../../components/shared'
import { useOpenTerminal } from '../../hooks/useOpenTerminal'
import { roadmapLaunch, type RoadmapAction } from '../../../shared/roadmap/roadmapActions'

/** Stages a roadmap action in the planner launch dialog; an action whose ids fail their rules stages nothing. */
export function useRoadmapLaunch(): (action: RoadmapAction) => void {
  const openTerminal = useOpenTerminal()
  return useCallback((action: RoadmapAction) => {
    const launch = roadmapLaunch(action)
    if (!launch) return
    void openTerminal(launch).catch((err: unknown) =>
      toastCliError({ message: err instanceof Error ? err.message : String(err) })
    )
  }, [openTerminal])
}

// The runs of the factory, read once for all the buttons that need to know them.
import { useEffect } from 'react'
import { create } from 'zustand'
import type { FactoryRunSummary } from '../../shared/types/factory'
import { registerQuery } from '../hooks/queryRegistry'
import { createTopicSubscription } from '../hooks/topicSubscription'
import * as factoryApi from './factoryApi'

const useStore = create<{ runs: readonly FactoryRunSummary[] | undefined }>(() => ({ runs: undefined }))

let users = 0
let stop: (() => void) | undefined
let asked = 0

/** What a heartbeat changes is of no interest to the buttons, so it draws none of them again. */
const signature = (runs: readonly FactoryRunSummary[] | undefined): string =>
  JSON.stringify(runs?.map(({ run_id, status, epic_slug, feature_slug, plan_path }) => [run_id, status, epic_slug, feature_slug, plan_path]))

async function read(): Promise<void> {
  const question = (asked += 1)
  try {
    const { runs } = await factoryApi.getRuns()
    if (question === asked && users > 0 && signature(runs) !== signature(useStore.getState().runs)) useStore.setState({ runs })
  } catch (error) {
    console.error('[factory] reading the runs failed:', error)
  }
}

function use(): () => void {
  users += 1
  if (users === 1) {
    const unregister = registerQuery(['factory', 'runs'], () => void read())
    const topic = createTopicSubscription('factory/runs/*', window.cfab.watch, window.cfab.events)
    stop = () => { unregister(); topic.dispose() }
    void read()
  }
  return () => {
    users -= 1
    if (users > 0) return
    stop?.()
    // They would be out of date for whoever asks next.
    useStore.setState({ runs: undefined })
  }
}

/** Undefined until they were read. */
export function useKnownRuns(): readonly FactoryRunSummary[] | undefined {
  useEffect(use, [])
  return useStore((state) => state.runs)
}

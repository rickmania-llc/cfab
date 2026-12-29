import { create } from 'zustand'
import type { SecondBot } from '../../shared/bots/nextStep'

type Answer = 'open' | 'send' | 'cancel'

export const useSecondBotQuestion = create<{ second: SecondBot | null; answer: (answer: Answer) => void }>(() => ({ second: null, answer: () => {} }))

/** One question at a time; an earlier one that nobody answered counts as cancelled. */
export function askSecondBot(second: SecondBot): Promise<Answer> {
  useSecondBotQuestion.getState().answer('cancel')
  return new Promise((resolve) => {
    const answer = (given: Answer): void => {
      useSecondBotQuestion.setState({ second: null, answer: () => {} })
      resolve(given)
    }
    useSecondBotQuestion.setState({ second, answer })
  })
}

import assert from 'node:assert/strict'
import type { ThrowawayAccount } from '../throwawayAccount'
import { Lab, settled } from './doubles'
import { SECOND, SID, stamp, STORE, T0 } from './fixtures'
import { aPermission, FollowLab, newHelper } from './requests'
import type { Definition } from './runner'

const NEW = '1111111111111111'
const LEFT = 'The planner is working again, so it was left running.'
const NEVER = 'The new bot did not keep running, so the old one was left as it is.'
const status = (state: string, source = 'agent'): Record<string, unknown> => ({ status: { state, kind: null, source, since: stamp(T0) } })

class HandOverLab {
  readonly lab: Lab
  readonly ended: string[][] = []
  answer: string | null | undefined

  constructor(account: ThrowawayAccount) {
    this.lab = new Lab(account, { endSessions: async (ids) => {
      this.ended.push(ids)
      return ids.map((id) => ({ id, how: 'ended', reason: null }))
    } })
  }

  async begin(): Promise<this> {
    this.lab.put(SID, { ...this.lab.live(), ...status('idle') })
    await this.lab.begin()
    return this
  }

  start(): void {
    void this.lab.directory.handOver(SID, NEW).then((answer) => { this.answer = answer })
  }

  /** What the new or the old bot is after *ms*. */
  async becomes(id: string, over: Record<string, unknown>): Promise<void> {
    this.lab.write(id, { ...(this.lab.store.get(id) ?? this.lab.live({ type: 'factory' })), ...over })
    await settled()
  }
}

export function handOverChecks(account: ThrowawayAccount): Definition[] {
  const begun = async (): Promise<HandOverLab> => {
    const lab = await new HandOverLab(account).begin()
    lab.start()
    return lab
  }
  return [
    ['[R9-T19] the old bot ends after the new one reports a status', async () => {
      const lab = await begun()
      await lab.becomes(NEW, status('unknown', 'none'))
      await lab.lab.clock.advance(SECOND)
      assert.deepEqual(lab.ended, [])
      await lab.becomes(NEW, status('working'))
      await lab.lab.clock.advance(SECOND / 2)
      assert.deepEqual([lab.ended, lab.answer], [[[SID]], null])
      await lab.lab.clock.advance(30 * SECOND)
      assert.equal(lab.ended.length, 1)
    }],
    ['[R9-T20] a new bot that says nothing counts once it has lived long enough', async () => {
      const lab = await begun()
      await lab.becomes(NEW, status('unknown', 'none'))
      await lab.lab.clock.advance(1900)
      assert.deepEqual(lab.ended, [])
      await lab.lab.clock.advance(300)
      assert.deepEqual([lab.ended, lab.answer], [[[SID]], null])
    }],
    ['[R9-T21] the old bot stays when the new one ends within that time', async () => {
      const lab = await begun()
      await lab.becomes(NEW, status('unknown', 'none'))
      await lab.lab.clock.advance(SECOND)
      await lab.becomes(NEW, { ended: { at: stamp(T0), how: 'unexpected', cause: 'crash', exit_code: 1, signal: null } })
      await lab.lab.clock.advance(30 * SECOND)
      assert.deepEqual([lab.ended, lab.answer], [[], NEVER])
    }],
    ['[R9-T22] the old bot stays when the new one never appears', async () => {
      const lab = await begun()
      await lab.lab.clock.advance(19 * SECOND)
      assert.equal(lab.answer, undefined)
      await lab.lab.clock.advance(2 * SECOND)
      assert.deepEqual([lab.ended, lab.answer], [[], NEVER])
    }],
    ['[R9-T23] the old bot stays when it works again', async () => {
      const lab = await begun()
      await lab.becomes(SID, status('working'))
      await lab.becomes(NEW, status('working'))
      await lab.lab.clock.advance(SECOND)
      assert.deepEqual([lab.ended, lab.answer], [[], LEFT])
    }],
    ['[R9-T24] an old bot with an open request at the second look stays', async () => {
      const ended: string[][] = []
      const lab = await new FollowLab(account, { endSessions: async (ids) => { ended.push(ids); return null } }).bots({ [SID]: {}, [NEW]: { type: 'factory' } }, newHelper)
      await lab.live({ status: status('idle').status, requests: [aPermission()] }, SID)
      await lab.live({}, NEW)
      const answer = lab.lab.directory.handOver(SID, NEW)
      await lab.lab.clock.advance(3 * SECOND)
      assert.deepEqual([await answer, ended], ['The planner is asking something, so it was left running.', []])
    }],
    ['[R9-T25] an old bot that has ended by itself meanwhile is no error', async () => {
      const lab = await begun()
      await lab.becomes(SID, { ended: { at: stamp(T0), how: 'ended', cause: 'exit', exit_code: 0, signal: null } })
      await lab.becomes(NEW, status('working'))
      await lab.lab.clock.advance(SECOND)
      assert.deepEqual([lab.ended, lab.answer], [[], null])
    }],
    ['[R9-T26] nothing in the hand-over starts a bot', async () => {
      const started: string[] = []
      const refuse = (what: string) => (): never => { started.push(what); throw new Error(what) }
      const lab = new Lab(account, {
        store: async () => STORE, linkSession: async () => null, endSessions: async () => null,
        launcher: () => ({
          canHold: refuse('canHold'), start: refuse('start'), reopen: refuse('reopen'), hasWindow: () => false, isSwitchedOff: () => false,
          nameOf: () => undefined, viewOpened: () => {}
        }) as never
      })
      for (const id of [SID, NEW]) lab.put(id, { ...lab.live(), ...status('idle') })
      await lab.begin()
      const answer = lab.directory.handOver(SID, NEW)
      await lab.directory.relink(SID, { kind: 'epic', epic: 'store-ops' })
      await lab.directory.earlier({ kind: 'epic', epic: 'store-ops' })
      lab.directory.storeChanged()
      lab.directory.runsChanged()
      lab.directory.knowledgeChanged('storefront')
      await lab.clock.advance(30 * SECOND)
      await answer
      assert.deepEqual(started, [])
    }]
  ]
}

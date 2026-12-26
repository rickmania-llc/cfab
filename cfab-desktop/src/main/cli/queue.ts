// The mutation serialization queue (RD d5-cli-invoker R4) -- one app-side
// writer at a time, in strict submission order, while reads/queries stay
// entirely off this queue and run concurrently. Sits between `spawn.ts`
// (step 2) and everything that calls `cli.mutate` (`CliInvoker.ts`).
//
// The anti-wedge guarantee (R4: "a hung/slow spawn must not wedge the
// queue") is structural, not a separate timer owned here: `spawnCfab`
// (spawn.ts) NEVER rejects and ALWAYS settles within its own timeout, so a
// task built from it always resolves in bounded time. This queue's only
// job is strict FIFO ordering + a clean drain regardless of whether an
// individual task's outcome was success or a typed failure -- it never
// needs its own redundant per-op timeout.

export type QueuedTask<T> = () => Promise<T>

/**
 * A one-writer FIFO serial queue. `enqueue` chains each task off the tail
 * of every task submitted before it, so tasks run strictly one-at-a-time in
 * submission order; the tail itself is normalized to always settle
 * (resolved, never rejected) so ONE task's outcome -- success or failure --
 * never blocks the next task from running. Reads/queries never call
 * `enqueue` at all (R4: "bypass it entirely"), so they are trivially
 * concurrent with whatever this queue is currently running.
 */
export class MutationQueue {
  private tail: Promise<unknown> = Promise.resolve()

  /**
   * Submits `task`, returning a promise that resolves/rejects with `task`'s
   * own outcome once every previously-enqueued task has settled (in
   * submission order). Never throws synchronously; never wedges on a prior
   * task's rejection (a task that itself calls `spawnCscode`/`toCliResult`
   * never rejects in practice, since both are designed to always resolve
   * to a typed outcome -- the `.then(task, task)` shape below is a
   * defensive belt-and-braces guarantee, not the primary anti-wedge
   * mechanism).
   */
  enqueue<T>(task: QueuedTask<T>): Promise<T> {
    const run = this.tail.then(task, task)
    this.tail = run.then(
      () => undefined,
      () => undefined
    )
    return run
  }
}

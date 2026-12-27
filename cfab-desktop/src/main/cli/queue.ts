export type QueuedTask<T> = () => Promise<T>

/** Runs mutations one at a time, in order; reads bypass it. It needs no timeout: every `cfab` spawn settles. */
export class MutationQueue {
  private tail: Promise<unknown> = Promise.resolve()

  /** Settles as `task` does, once every earlier task has settled; an earlier failure does not block it. */
  enqueue<T>(task: QueuedTask<T>): Promise<T> {
    const run = this.tail.then(task, task)
    this.tail = run.then(
      () => undefined,
      () => undefined
    )
    return run
  }
}

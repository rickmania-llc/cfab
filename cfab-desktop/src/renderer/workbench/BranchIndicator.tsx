// The status bar's branch picker: switch between cfab store branches, or fork a new one from the active branch.
// A switch reloads the whole workbench through main's `store:reloaded`; a create changes no store content, so it
// only refetches this picker's own list.
import { useState } from 'react'
import { GitBranch, Loader2, Plus } from 'lucide-react'
import { useBranches, useCreateBranch, useSwitchBranch } from '../hooks/useBranch'
import { toastCliError, toastCliSuccess } from '../components/shared'
import { toCliToast } from '../cliError'
import './chrome.css'

export function BranchIndicator() {
  const { data: branches, refetch } = useBranches()
  const currentBranch = branches?.find((branch) => branch.is_active)
  const { mutate: switchBranch, isPending: isSwitching, error } = useSwitchBranch()
  const { mutate: createBranch, isPending: isCreating } = useCreateBranch()
  // `null` shows the picker; a string (empty at first) shows the new-branch name field instead.
  const [draftName, setDraftName] = useState<string | null>(null)
  const isPending = isSwitching || isCreating

  function handleChange(name: string): void {
    if (!name || name === currentBranch?.name) return
    void switchBranch(name).catch(() => {
      // Surfaced via `error` below; swallow here so an unhandled-rejection
      // warning never reaches the console for a user-facing failure.
    })
  }

  // A failed create keeps the field open with the typed name so it can be corrected and resubmitted.
  function submitDraft(): void {
    const name = draftName?.trim()
    if (!name || isCreating) return
    void createBranch(name)
      .then(() => {
        setDraftName(null)
        refetch()
        toastCliSuccess(`Branch created — ${name}`)
      })
      .catch((err: unknown) => toastCliError(toCliToast(err)))
  }

  return (
    <div
      style={{ display: 'flex', alignItems: 'center', gap: 6 }}
      title={error ? `Branch switch failed: ${error.message}` : "cfab store branch (not a project's git branch)"}
    >
      {isPending ? <Loader2 size={14} className="dv-spin" /> : <GitBranch size={14} />}
      {draftName === null ? (
        <>
          <select
            className="cfab-branch-select"
            aria-label="Current branch"
            value={currentBranch?.name ?? ''}
            disabled={isPending || !branches}
            onChange={(event) => handleChange(event.target.value)}
          >
            {!currentBranch && <option value="">(no branch)</option>}
            {(branches ?? []).map((branch) => (
              <option key={branch.name} value={branch.name}>
                {branch.name}
              </option>
            ))}
          </select>
          <button
            type="button"
            className="cfab-branch-create"
            title={currentBranch ? `Create a branch from ${currentBranch.name}` : 'Create a branch'}
            aria-label="Create branch"
            disabled={isPending}
            onClick={() => setDraftName('')}
          >
            <Plus size={14} />
          </button>
        </>
      ) : (
        <input
          autoFocus
          className="cfab-branch-name"
          aria-label="New branch name"
          title="Lowercase letters, digits and hyphens. Enter creates it, Esc cancels."
          placeholder="new-branch-name"
          maxLength={50}
          spellCheck={false}
          autoComplete="off"
          value={draftName}
          // Read-only rather than disabled while the create runs: disabling would drop focus and fire the cancelling blur.
          readOnly={isCreating}
          onChange={(event) => setDraftName(event.target.value)}
          onKeyDown={(event) => {
            if (event.key === 'Enter') submitDraft()
            else if (event.key === 'Escape' && !isCreating) setDraftName(null)
          }}
          onBlur={() => {
            if (!isCreating) setDraftName(null)
          }}
        />
      )}
    </div>
  )
}

export default BranchIndicator

## Antigravity (`agy`) review execution

Use the existing CLI run records, reports, and review checklist. Follow the
workflow's source-directory rule: review fixes belong in the recorded
`project_root` on its dev branch, not in the historical factory worktree.

The optional `playwright-cli` dependency is needed only when the user requests
browser automation during terminal review, or a rerun's instructions use it. If
the `playwright-cli` skill is available, load it; otherwise invoke the
installed `playwright-cli` through `run_command`. If neither is available,
report the missing optional capability and continue the other review work. Do
not install it or start a browser implicitly.

Honor previously supplied URLs, credentials, test steps, and authorization;
ask only for missing information. Run requested log tails via `run_command`
with `IsDaemon: true`, inspect output with `manage_task(Action="status")`, and
stop them with `manage_task(Action="kill")` when finished.

Reruns go through `factory-tester`. When the reviewer asks for `rerun M-n` or
`rerun failing`, resolve the tiers with
`resolve_models --client agy --config @@GEMINI_CONFIG@@/cfab/factory-config.json`,
ask the rerun's track question, and delegate to `invoke_subagent` with
`TypeName: "factory-tester"` and `mode: rerun` in the review worktree that
bookkeeping's `review_worktree` creates, following the workflow's steps in
order. An environment failure is reported to the user, who retries or stops;
the review worktree and placed files are removed either way.

For the backlog, decide by `findings.json` `schema_version`: on version 2,
pre-existing problems are already filed (no "backlog proposals" decision and no
`file B-n`), shown via `cfab backlog list --run {run_id}` and adjusted with
`cfab backlog dismiss` / `cfab backlog change --by cfab-review`; on version 1,
undecided `B-n` proposals stay decisions.

For `approved` only, before `cfab record-sign-off`, repeat the confirm check as the
workflow says: `backlog-checker` in confirm mode through `invoke_subagent` for items without a
record, items not confirmed whose code changed, and items whose record is not of
the present tip of the dev branch; then one `cfab backlog confirm {run_id}
--checks-file -`. Show which items will be closed and which go back.

At `finish`, run `record_outcomes`, then check `cfab backlog list --run {run_id}`
(calling `cfab backlog file-run {run_id}` first if nothing is filed yet and the
run has eligible pre-existing problems), then call `cfab backlog file-review {run_id} --input <file>`.
Write `backlog-handoff.md` with only approved RD amendments, amended expectations,
and `not_filed` items (ending with `## Filed in the backlog` listing item numbers
only when any of those exist, or literally `(none)` otherwise). Then record the
sign-off with `cfab record-sign-off … --reports {factory_dir}`, as the workflow
lists them. Show a refusal, fix what it names, and call again. Review never calls
a planner verb.

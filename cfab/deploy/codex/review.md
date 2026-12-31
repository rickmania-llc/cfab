## Codex review execution

Use the existing CLI run records, reports, and review checklist. Follow the
workflow's source-directory rule: review fixes belong in the recorded
`project_root` on its dev branch, not in the historical factory worktree.

The optional `playwright-cli` dependency is needed only when the user requests
browser automation during terminal review, or a rerun's instructions use it. If a Codex `playwright-cli` skill is
available, load it. Otherwise read the existing local skill at
`@@HOME@@/.claude/skills/playwright-cli/SKILL.md` and its referenced files, if
present, then invoke the installed `playwright-cli` through the shell. Its
Claude `allowed-tools` metadata does not configure Codex permissions. If neither
the skill nor the CLI is available, report the missing optional capability and
continue the other review work. Do not install it or start a browser implicitly.

Honor previously supplied URLs, credentials, test steps, and authorization;
ask only for missing information. Run requested log tails in a tracked shell
session, read updates with the native process tool, and stop them when finished.

Reruns go through the tester role. When the reviewer asks for `rerun M-n`
or `rerun failing`, resolve the tiers as the workflow says, ask the
rerun's track question through the user-input capability, and delegate to
the `factory-tester` role with `mode: rerun` in the review worktree that
bookkeeping's `review_worktree` creates, following the workflow's steps
in order. An environment failure is reported to the user, who retries or
stops; the review worktree and the placed files are removed either way.

For the backlog, decide by `findings.json` `schema_version`: on version 2,
pre-existing problems are already filed (no "backlog proposals" decision and no
`file B-n`), shown via `cfab backlog list --run {run_id}` and adjusted with
`cfab backlog dismiss` / `cfab backlog change --by cfab-review`; on version 1,
undecided `B-n` proposals stay decisions.

For `approved` only, before `cfab record-sign-off`, repeat the confirm check as the
workflow says: `backlog-checker` in confirm mode as native subagents for items without a
record, items not confirmed whose code changed, and items whose record is not of
the present tip of the dev branch; then one `cfab backlog confirm {run_id}
--checks-file -`. Show which items will be closed and which go back.

At `finish`, record the sign-off with `cfab record-sign-off … --reports {factory_dir}`
after running `record_outcomes`, checking `cfab backlog list --run {run_id}`
(calling `cfab backlog file-run {run_id}` first if nothing is filed yet and the
run has eligible pre-existing problems), calling `cfab backlog file-review {run_id} --input <file>`,
and writing `backlog-handoff.md` with only approved RD amendments, amended expectations,
and `not_filed` items (ending with `## Filed in the backlog` listing item numbers
only when any of those exist, or literally `(none)` otherwise), as the workflow
lists them. Show a refusal, fix what it names and call again. Review never calls
a planner verb.

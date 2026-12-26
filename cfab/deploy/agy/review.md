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

At `finish`, record the sign-off with `cfab record-sign-off … --reports {factory_dir}`
after `record_outcomes` and `backlog-handoff.md`, as the workflow lists them.
Show a refusal, fix what it names, and call again. Review never calls a planner
verb.

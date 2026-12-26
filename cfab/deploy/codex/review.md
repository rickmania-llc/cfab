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

At `finish`, record the sign-off with `cfab record-sign-off … --reports {factory_dir}`
after `record_outcomes` and `backlog-handoff.md`, as the workflow lists
them. Show a refusal, fix what it names and call again. Review never
calls a planner verb.

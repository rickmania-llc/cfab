---
name: cfab-index
description: "Runs the initial index of one project. Registers the repository if needed, shows the plan and what it leaves out, then maps every indexable directory with parallel worker agents and finalizes the code-map. Use only when the user asks to index a project that has no code-map yet (a first index, or a full re-index after a reset), to continue such a run, or when /cfab-knowledge hands off with index init. Not for updating, refining, diffing or searching an existing code-map; that is /cfab-knowledge."
argument-hint: "[project-id | path] [--workers N]"
allowed-tools: Bash(cfab *)
---

# /cfab-index

You run the **initial index** of one project in this session: from an unregistered git repository, or a registered project with no complete code-map, to a complete code-map. The CLI plans the tree, hands out units of work and owns every store write. You drive it: you show the plan, wait for the user's go-ahead, dispatch worker agents in parallel under a cap, judge each unit by the store, and report.

Two worker agents do the reading and writing:

- **`index-mapper`** maps one unit: it writes one node for every directory of the unit.
- **`index-finalizer`** writes the orientation at the start of a run (task `orientation`) and the project documents at the end (task `finalize`).

## Invocation

```
/cfab-index [project-id | path] [--workers N]
```

- **The target** is a registered project id, or a directory. Without one it is the session's working directory.
- **`--workers N`** is the cap: the largest number of workers in flight. An integer from 1 to 8; the default is 4. A value outside 1 to 8 is not used: say so and ask for one inside the range.

The user may type the command, or the model may load this skill (that is how `/cfab-knowledge` hands off). Either way nothing is dispatched before the user's go-ahead.

## The CLI's Answers

Every `cfab` command prints one JSON object on standard output. `ok` says whether it worked. A view answers in `data`, a write verb in `post_cascade`. A refusal carries `error.code` and `error.details.reason`; branch on the reason. Exit code 1 means refused, 2 a store error, 4 a lock timeout. You need nothing else from the `cfab` gateway skill, and you do not load it; the workers preload it.

## Permissions

A run needs two permissions, and the user owns both. No bypass flag is ever used, and no other Claude Code process is started.

- **Reading the repository.** Reads need no approval inside the session's working directories. So the session is started in the repository, or the repository is added to it with `/add-dir`. When the target directory is neither, say before the go-ahead that every read by a worker will ask, and that starting the session in the repository avoids it.
- **Running `cfab`.** This skill's `allowed-tools: Bash(cfab *)` lets the turn that invoked it run `cfab` without asking. That grant ends with the user's next message and does not reach a later turn or a worker. Running `cfab` without a prompt for the whole run takes these allow rules in the user's own settings (the user settings file, not the repository's: a rule approved from a prompt is saved in the repository's local settings file):

  ```json
  {
    "permissions": {
      "allow": [
        "Bash(cfab list *)", "Bash(cfab show *)", "Bash(cfab project path *)",
        "Bash(cfab index progress *)", "Bash(cfab index next *)", "Bash(cfab index write-node *)",
        "Bash(cfab index orient *)", "Bash(cfab index finalize *)", "Bash(cfab index fail *)"
      ]
    }
  }
  ```

  They are the verbs a run calls, and no others. Never suggest `Bash(cfab *)` for the user's settings: it would also approve the verbs that reset or delete store data, in every session and for every worker, while the workers read the repository's text. A registration, a list change or a reset made in a later turn still asks, and each comes only at the user's word. You never edit a settings file and never ask a worker to.

A worker runs `cfab` commands and nothing else in the shell; a node body goes in as a here-document, which is part of the same command. **The permission note** you show with the plan says these two things in a few lines and shows the rules block.

## Boundaries

You never:

- walk the tree, or form, split or merge a unit, or decide whether a directory is ready: the CLI does that;
- read a source file or a node: the workers do that;
- write the store except through `cfab` verbs;
- change the unit size;
- add a pattern to an exclusion list on your own, or name a directory to exclude;
- run `index reset` or `index fail` without the user's explicit answer;
- edit the repository.

---

## 1. Finding the Project

1. `cfab list projects`. Each entry has `id`, `name`, `path` (the directory on this machine, or null), `folder`, `status` and `archived`. Look here first: `register-project` checks the id before the directory, so with the default id an already registered directory answers `id_taken`, which does not name it.
2. The target is a registered project when the argument is one of the ids, or when the target directory equals an entry's `path` or lies inside it. In the second case say which project you took, and that the whole project is indexed, not the subdirectory.
3. An archived project: say so, name `cfab unarchive-project {project_id}`, and stop.
4. Otherwise the directory is not registered: register it.

## 2. Registering

- Check that the directory holds a `.git` entry. When it does not, say that the directory is not the top of a repository and that registering a subdirectory indexes only that subdirectory, and ask for the repository's top directory or a confirmation.
- Propose an id and a display name: the id as `register-project` derives it (the folder name in lower case, every character outside letters, digits, `-` and `_` replaced by `-`), the name as the folder name. Ask the user to accept or change them. A registration cannot be removed, only archived, so it is never made unasked.
- `cfab register-project {directory} --id {id} --name "{name}"`. Read `post_cascade.project_id`, `branch`, `exclude_copied_from` (`machine` or `starter`) and `exclude_count`.
- Refusals:
  - `already_registered`: use `details.registered_as` as the project.
  - `id_taken`: ask for another id.
  - `invalid_id`: ask for an id.
  - `not_a_git_work_tree`: say that the directory is not in a git repository, and stop.
  - A machine config that does not load cleanly: pass on the message, and stop.

## 3. Reading the State

`cfab index progress {project_id}`. Section 8 decides what you do with the answer. The plan below is the case of a project with no run: `state: "needs_orientation"`, `plan.available: true`. The exclusion list can change only while the status is `pending`. A project with no run whose status is `failed` or `in_progress` (left by `index fail` before any run, or by the legacy indexer stopping before its first node) gets the plan without the offer to change the list: say that a list change needs a reset, and offer the reset procedure of section 8 beside the go-ahead.

## 4. The Plan

Show it from the `index progress` answer, with the directory from `cfab list projects`:

```
Initial index: plan

Project      {project_id} ({name})
Repository   {path}
             branch {repository.branch}, commit {first 12 of plan.commit}
To map       {directories.total} directories, {files_total} files, in {units.total} units
Workers      up to {cap} at a time ({units.ready} units can start at once)
Unit size    up to {config.unit_max_dirs} directories or {config.unit_max_files} files

Left out by the exclusion list ({whose list}; {number of patterns in config.exclude} patterns):
  {pattern}   {directories} directories, {files} files   {top, up to 3}{, and N more places}
  ...
Skipped, because no node can be written for them:
  {top, up to 3}{, and N more}   {directories} directories, {files} files   {reason in words}
Never in a plan: anything git does not track (ignored and untracked directories), and submodules.

Before you say go: {the permission note}
While a round runs, `cfab index progress {project_id}` in another terminal shows the count moving.

Go ahead, change the exclusions, or stop?
```

- For a project with no run whose status is not `pending`, the last line is: Go ahead, reset to change the exclusions, or stop?

- **Whose list** comes from `plan.exclude_source`:
  - `project`: "the project's own list"; for a project registered in this invocation add "copied from this machine's list" or "copied from the starter list that ships with cfab", by `exclude_copied_from`.
  - `machine`: "this machine's list; the project has none of its own yet and gets a copy when the run starts".
  - `starter`: "the starter list that ships with cfab; the project gets a copy when the run starts".
- The rows come from the `excluded` report (one per pattern that removed something) and the `skipped` report (one per reason). Patterns that removed nothing are not listed; the count of patterns tells the user they exist.
- **The reasons in words:** `named_index_md`, "the directory is named `index.md`, which is the name of a node file"; `backslash_in_name`, "the directory name holds a backslash".
- Either "left out" block is omitted when its report is empty.
- A non-empty `warnings`: say that this machine's exclusion list could not be read cleanly and that the starter list was used in its place, and quote the warning.
- **The permission note** is the one under Permissions: reading needs the session in the repository, and a prompt-free run needs the allow rules under Permissions in the user's own settings, which you do not write. Show the rules as the block there gives them.

## 5. Changing the Exclusions

Only here, before the run starts.

- The user says what to leave out or bring back. Turn that into one `cfab index configure {project_id}` call with the engine's options: `--add-exclude PATTERN`, `--remove-exclude PATTERN`, `--set-exclude PATTERN` (repeated, for exactly these), `--clear-excludes`, `--excludes-from-machine`. A pattern is a directory name, which matches at any depth, or a path from the project root; there are no wildcards.
- Use the user's words. You propose no pattern of your own, and you do not change the unit size.
- After the call, read `cfab index progress {project_id}` again and show the plan again with the new totals. Repeat until the user says go or stop.
- Refusals: `pattern_in_list` and `pattern_not_in_list` are explained with the list as it stands. `run_started` means the status is no longer `pending`. Read the state again. With no run, say that the list changes only after a reset and offer the reset procedure of section 8; with a run, follow section 8.

## 6. The Go-Ahead

No worker is dispatched until the user says go. This holds whether the user typed the command or the model loaded the skill. "Stop" ends the skill with nothing changed beyond the registration and any list change the user asked for.

## 7. A Project That Is Complete

Change nothing. Report the status, `indexed_at`, the first twelve characters of `git_commit`, and `whole`, and name two options: an incremental `update` in `/cfab-knowledge`, or a full re-index. A full re-index removes every node and returns the project to `pending`; it runs only on the user's explicit confirmation, by the reset procedure of section 8, and then the plan is shown as for a new project.

## 8. The States You Explain

Read `cfab index progress {project_id}` before you ask for work, and again whenever `index next` refuses. Tell the user in plain words what is wrong and what fixes it, and dispatch nothing until it is fixed. Decide in this order:

1. `status: "complete"`: section 7. With the problem `run_state_present`, see the table.
2. `plan.available: false`: the plan cannot be made. The cause is the `cause` of the problem `plan_unavailable`, or the problem `exclude_list_missing`. Test `plan.available` and `problems` here, not `state`: a project with no run reads `needs_orientation` even when no plan can be made.
3. `state: "needs_reset"`.
4. A run exists (`run.present: true`): the questions under "A run that already exists".
5. Otherwise: a new run, sections 4 to 6.

| The CLI reports | You say | You offer |
|---|---|---|
| `plan_unavailable`, cause `project_unresolved` | `{project_id}` is registered, but its repository is not found on this machine. Tell cfab where it is with `cfab config project-roots add <the directory that holds {folder}>` or `cfab config override set {project_id} <its directory>`, then run `/cfab-index` again. Nothing was changed. | nothing |
| cause `no_commit` | The repository has no commit yet. The index maps the tracked files of a commit: make a first commit, then run `/cfab-index` again. | nothing |
| cause `baseline_unavailable` | This run started from commit `{run.baseline_commit}`, and that commit is no longer in the repository; its history was rewritten. Restore the commit, or start over with a reset. | a reset |
| cause `git_failed` | git could not read the repository, with the engine's message. Check that the directory is still a git repository and that git is installed. | nothing |
| problem `exclude_list_missing` | A run is recorded for `{project_id}`, but the project has no exclusion list of its own, and a run never borrows the machine's. The only way forward is a reset; the next run gives the project its list. | a reset |
| `state: "needs_reset"` | `{project_id}` has code-map nodes with no run behind them. The legacy indexer leaves a project like this when it stops part way, and so does an import of a half-indexed project. The nodes cannot be adopted, because the commit they describe is not known. | a reset |
| `complete` with `run_state_present` | First read `index progress` once more: a view taken at the very end of a finalize can show this once. If it is still there, the last finalize was interrupted after it completed the project, and one leftover file remains. `cfab index finalize {project_id}` with no options clears it and changes nothing else. | to run that command |
| `files_mismatch` on a project that is not `complete` | Nothing. It is normal from the first node until finalize when the project already has an `index.json`. | |
| `index_json_unreadable`, from `index finalize` or `index reset` | The engine's message as it is (repair or remove the project's `index.json`), and that you have changed nothing. | nothing |
| `LOCK_TIMEOUT` from a view or a verb | Make the same call again, three times at most. After that: the store is busy, an import may be running; try again when it has finished. | |

### The Reset Procedure

The only way a reset runs. Used wherever a reset is offered, and never without the user's answer.

1. `cfab index reset {project_id}` without the option. It changes nothing and answers `confirmation_required` with `details.nodes` and `details.run_state_present`.
2. Say what a reset removes and keeps. It removes the `{nodes}` nodes, the legacy marker files and the run in progress, and returns the project to `pending`. It keeps the registration, the project's exclusion list, the systems and their documents, and the overview and tech stack until the next finalize replaces them. Ask: reset `{project_id}`?
3. Only after the user's confirmation, on a yes, run `cfab index reset {project_id} --confirm`. Then read `index progress` and show the plan (section 4).

### A Run That Already Exists

The engine keeps no record of who is working on a run. The exclusion list is fixed now, so no change to it is offered; say that a change needs a reset.

- **Status `in_progress`.** Ask once: the run on `{project_id}` is in progress, `{directories.documented}` of `{directories.total}` directories mapped, started `{run.started_at}`; cfab does not record who is working on a run, so if another session is indexing this project now, both would do the same work; that costs tokens and does not damage the store; continue here? A yes is the go-ahead of the resumed run.
- **Status `failed`.** The run was given up earlier with `{directories.documented}` of `{directories.total}` mapped; nothing was deleted; take it up again? A yes is the go-ahead.
- **Status `pending` with a run.** The orientation is stored and no node is written yet. Show the plan without the offer to change the list, and ask for the go-ahead.
- **Asked once.** The question is put once per invocation. The loop does not ask again, also not after a compaction: every progress line you print names the project and the round, and that carries the answer.

### The Checkout Has Moved

Both views carry `repository.on_baseline` and the two commits (`index next`: `plan.commit` and `repository.head`; `index progress`: `run.baseline_commit`, `repository.head`, `repository.branch`). Check them before every dispatch, because `index next` still hands out units while the checkout is off the baseline.

- **Off the baseline** (`on_baseline: false`). Pause. Say: the run started from commit `{baseline, 12 characters}`, and the checkout is now at `{head, 12 characters}` on `{branch}`, which does not contain that commit; node writes are refused until the checkout is on a commit that does; nothing is lost and the project is not marked failed; check out the branch the run started on and say "continue", or run `/cfab-index` again later. Dispatch nothing, run no `git` command, and never run `index fail` for this. On "continue", read the state again.
- **Moved but still on the line** (`on_baseline: true`, head not equal to the baseline). Warn once per invocation and go on: the file lists come from the starting commit while the workers read the files as they are now, so some nodes may describe newer files; the first `update` in `/cfab-knowledge` evens that out.

## 9. The Run Loop

After the go-ahead, repeat one round until the project is complete, the run pauses, or nothing more can be dispatched.

### One Round

1. `cfab index next {project_id} --batch {cap + number of stuck units} --summary`, with the number of stuck units counted after judging the last round's units. Normally that is `--batch {cap}`. A refusal: section 8.
2. Act on `data.state`:

| `state` | You |
|---|---|
| `needs_orientation` | dispatch one `index-finalizer` with the task `orientation` and wait. Then the next round. If the state is still `needs_orientation` after two such dispatches, stop and pass on the worker's reason. |
| `units` | check the checkout (section 8), then dispatch as below. |
| `finalize` | check the checkout, dispatch one `index-finalizer` with the task `finalize` and wait. Then the next round. If the state is still `finalize` after two such dispatches, stop and pass on the worker's reason. |
| `complete` | report (section 10) and end. |
| `needs_reset` | explain it and offer the reset (section 8). This can appear mid-run when an import replaced the project. |

### Dispatching Units

- From `data.units`, in the order given, leave out the stuck units and take the first `cap`. For each, note the unit id and its `directory_count`.
- Dispatch one `index-mapper` per unit, all in one message, so they run at the same time. Then wait for all of them: you wait for every worker of a round before you ask `index next` for more work. Never more than `cap` workers are in flight.
- The dispatch is the Agent tool (named Task in older versions) with the agent's name. Pass no model: workers run on the session's model. No background dispatch.

```
Use the index-mapper subagent:
- Project ID: {project_id}
- Unit: {unit}
```

```
Use the index-finalizer subagent:
- Project ID: {project_id}
- Task: orientation | finalize
```

### Judging a Unit

By the store, never by the worker's answer or by how it ended.

- After the round, make the next round's `index next` call. A dispatched unit that appears in `data.units` has its new `directory_count` there.
- A dispatched unit that does not appear is either done or beyond the batch's cut. For each such unit: `cfab index next {project_id} --unit {unit} --summary`. `directory_count: 0` is done.
- **Progress:** the count went down. The unit's stall count returns to zero. If directories remain, the unit comes back in a later round under the same id with only what is left, and it is dispatched again like any other.
- **Stalled:** the count is what it was. The unit's stall count goes up by one. At two the unit is stuck and is not dispatched again in this invocation.
- When a unit became stuck in this judging, the answer you judged by was cut with the old count: make the `index next` call again with the new count, and dispatch from that answer.
- A round that ends with `repository.on_baseline: false` stalls no unit: pause (section 8).
- A worker that failed to start, or returned an error, is judged the same way: by its unit's count.
- A `machine_path` refusal is the mapper's to handle inside its unit. You learn of it only through the count, and through the reason the mapper gives for a directory it left unwritten. The stuck rule is the same for every cause.

Each directory gets a bounded number of tries: a dispatch either writes at least one node, of which a unit has only so many, or it counts toward the limit of two. The loop cannot spin.

### When Only Stuck Units Are Ready

Other units keep being dispatched while any is ready. When every ready unit is stuck (`units_ready` is no more than the number of stuck units), stop dispatching. List each stuck unit with the directories it still holds (the `path` values of its `directories` in the last answer) and the last reason its worker gave, say how many directories are mapped and that every node written is kept, and ask:

- **Leave it.** The run stays as it is. Running `/cfab-index` again continues it and works only on what is unfinished.
- **Give it up.** Run `cfab index fail {project_id}`, which sets the status `failed`. Nothing is deleted, and `/cfab-index` can still take the run up again.
- **Try again now.** The stall counts are cleared and the loop goes on.

You run `cfab index fail` only for the answer "give it up". You never mark a run failed on your own.

### What You Keep

The project id, the cap, the round number, the stall count of each unit that has one, and whether the moved-checkout warning was given. Everything else is read again from the two views each round. You hold no file name, no node, no orientation and no source. If the counts are lost in a compaction they start again at zero, and the limit holds again from there.

## 10. Resume, Progress and the Report

### Resume

Invoking the skill again, in the same session, in a new one or after a compaction, starts at section 1 and section 3 and continues from what the store holds. You need nothing from an earlier conversation.

- A directory with a node is not dispatched again. That includes the directories a worker finished before its unit was interrupted: `index next` returns the unit under the same id with only the rest.
- The orientation is written only in state `needs_orientation`. With `orientation_stored: true` it is used as stored.
- Inside one session, "continue" after a pause or an interruption re-reads the state and goes on without asking for the go-ahead again.

### Progress

- After every round, one line from the `index next` answer:

  `[{project_id}] round {n}: {directories.documented} of {directories.total} directories mapped, {units_ready} units ready, stalled: {unit ids, or none}`

- At the start, after every fifth round, at a pause or a stop, and at the end, the fuller view from `cfab index progress {project_id}`: directories documented out of total, `units.remaining`, the stuck units, and what comes next (more units, finalize, or done).
- A worker's answer is not repeated to the user unless it stopped early; then its one-sentence reason is.

### The Report

When the state is `complete`, from `cfab index progress {project_id}`:

- the project, the number of nodes, and that `overview.md`, `tech-stack.md` and `index.json` are written, with no systems yet;
- the commit the index stands at (`git_commit`, twelve characters) and whether the index is whole (`whole`); if it is not, the `problems` by code and message;
- when the checkout moved during the run: that `update` in `/cfab-knowledge` brings the map to the current commit;
- that keyword search finds the new nodes now, and that semantic and hybrid search see them once the embeddings are refreshed, which `cfab rebuild` does when the user runs it (you do not run it);
- the next steps: in `/cfab-knowledge`, `explore` for system candidates, then `add` to document systems.

# Sessions

The runtime that holds an interactive agent session in a small helper process of its own, so that a terminal is a
window onto the session and not its owner. `cfab setup` places these files in the account; the CLI imports the
package `cfab_sessions` through a link. Python 3.10 or later, standard library only.

This document is the contract for programs that build on sessions. Later versions add to it and do not change what
stands here.

## 1. Where things are

| What | Place | Lives |
|---|---|---|
| Runtime files: `run.py`, `hook.py`, `shell.sh`, `interpreter` (one line: the chosen Python), `version`, the package `cfab_sessions/` | `${XDG_DATA_HOME:-$HOME/.local/share}/cfab/sessions/` | until setup removes them |
| Records: `records/<id>.json` and `records/<id>.lock` | `${XDG_STATE_HOME:-$HOME/.local/state}/cfab/sessions/` | until the user removes them |
| Hook contact per agent: `agents/<agent>.json`, and the helpers' log `helper.log` | the same state directory | |
| Settings: `sessions.json`; turned off: `sessions.off` exists | `${XDG_CONFIG_HOME:-$HOME/.config}/cfab/` | |
| Sockets `<id>.sock`, live files `live/<id>.json`, the index `procs/<pid>-<start>`, claims `claims/<agent>-<hash>` | the *runtime directory*: `$XDG_RUNTIME_DIR/cfab/sessions/` | until logout or reboot |

- With `XDG_RUNTIME_DIR` unset, or not a directory owned by the user with mode 0700, `/run/user/<uid>` is used when it
  passes the same test, else `live/` inside the state directory.
- The three `cfab/sessions/` directories (data, state, runtime) and everything below them are private: directories
  0700, files and sockets 0600. One that is a symbolic link, belongs to someone else or is open to others is refused:
  the helper does not start, and registering does nothing. Their parents are not checked.
- A socket path longer than the system allows counts as "cannot start".
- The record carries the socket's path, so a reader with other XDG variables still finds the helper.
- A session's ID is 16 lowercase hexadecimal characters.

## 2. The record

```json
{
  "record_version": 1,
  "id": "3f9a1c0b7d2e4f68",
  "revision": 12,
  "name": "planner: stock-alerts",
  "agent": {"name": "claude", "pid": 4242, "start": 987654, "boot": "<boot id>"},
  "conversation": {"id": "<current>", "earlier": ["<id>"]},
  "folder": "<absolute path>",
  "start_options": {"args": ["--permission-mode", "plan"], "env": {}},
  "type": "planner",
  "earlier_types": [{"type": "knowledge", "until": "<time>"}],
  "link": {"kind": "feature", "epic": "store-ops", "feature": "stock-alerts", "title": "Stock Alerts",
           "store": "<absolute path>", "branch": "main", "source": "command",
           "since": "<time>", "did": ["create-rd"]},
  "earlier_links": [],
  "status": {"state": "waiting", "kind": "permission", "report": "blocked", "source": "agent", "since": "<time>"},
  "connection": "held",
  "helper": {"pid": 4240, "start": 987650, "version": "<cfab version>", "proto": 1, "socket": "<absolute path>"},
  "windows": {"open": 1},
  "started_at": "<time>",
  "registered_at": "<time>",
  "updated_at": "<time>",
  "ended": null,
  "earlier_runs": []
}
```

- **A record exists only for a registered session.** A held session that has not registered has a live file and no
  record.
- `agent.name`: `claude` or `agy`. `start` is the process's start time in the system's own unit, `boot` the boot ID.
  With the pid they name one process for good.
- `type`: `planner`, `knowledge`, `index`, `factory`, `review` or `null`.
- `link.kind`: `epic`, `feature`, `roadmap`, `project` or `run`. The matching keys are `epic`, `feature`, `roadmap`,
  `project`, `run_id`; a `run` link also has `epic` and `feature` when they are known. `source`: `command`, `cli`,
  `run` or `user`. `did` lists, once each, the CLI verbs that created or changed something for that work, and `run`
  for a factory run it started or resumed. `earlier_links` hold the same object with `until`.
- `status.state`: `working`, `waiting`, `idle`, `ended`, or `unknown` for a session without a helper. `kind`:
  `permission`, `question`, `auth` or `null`. `report` is the agent's own word. `source`: `agent`, `screen` or `none`.
- `connection`: `held` or `not_connected`. For `not_connected`, `helper` is `null`.
- `ended`: `{"at", "how", "cause", "exit_code", "signal"}`. `how`: `ended` or `unexpected`. `cause`: `exit`, `end`,
  `crash`, `signal`, `helper_gone`, `computer_stopped`, `gone`.
- `earlier_runs`: one `{"started_at", "ended"}` for each time the session ran before it was reopened.
- Times are UTC, ISO 8601, to the second. `revision` goes up by one with each write.
- `start_options`: the settings of the start line that a reopening uses again. Empty when there were none.
- **No message text,** no terminal titles, and no other argument or variable of the agent.

**Reading.** Ignore keys you do not know and treat missing keys as absent. A record with a higher `record_version` is
shown with what can be read, and never written. Records may be watched as files in their one directory: each write
swaps in a whole file.

**Writing** goes only through `cfab_sessions.records`, which locks `<id>.lock`, reads, changes the writer's own fields,
keeps the keys it does not know, and renames.

| Fields | Writer |
|---|---|
| `status`, `connection`, `helper`, `windows`, `conversation`, `agent`, `start_options`, `ended` of a held session | its helper |
| the same fields of a session without a helper | the hook, and whoever finds the process gone |
| `type`, `earlier_types`, `link`, `earlier_links`, `name` | the hook, the CLI, the factory's note, `cfab sessions link` |
| `ended` of a session whose helper is gone | whoever finds it gone |

**Alive or gone.** A process is alive when a process with that pid has that start time and the boot ID is the current
one. A held session is live while its helper is alive, a `not_connected` one while its agent is. The presence of a
socket says nothing.

## 3. The live file and the index

`live/<id>.json`, written by the helper when it starts and when the conversation changes:

```json
{
  "live_version": 1,
  "id": "3f9a1c0b7d2e4f68",
  "agent": {"name": "claude", "pid": 4242, "start": 987654, "boot": "<boot id>"},
  "helper": {"pid": 4240, "start": 987650, "version": "<cfab version>", "proto": 1, "socket": "<absolute path>"},
  "conversation": null,
  "folder": "<absolute path>",
  "start_options": {"args": [], "env": {}},
  "state_dir": "<absolute path>",
  "store": "<absolute path>",
  "started_at": "<time>"
}
```

- Until the agent has started, `agent.pid` and `agent.start` are 0.
- `procs/<pid>-<start>` holds the session's ID. The helper writes it for its agent; the hook or the CLI writes it for a
  session without a helper.
- `state_dir` and `store` say which records and which store the session belongs to. A process that uses another state
  directory or another store treats the session as not its own. The store's path is compared as it is configured, made
  absolute but never resolved: the default store is a symbolic link that points somewhere else after a branch switch.
- `claims/<agent>-<hash>`: the first 32 characters of the SHA-256 of the conversation ID name it, the session's ID is
  in it. The claim is the lock on it, never the file's existence.
- A killed helper leaves its files behind. The next helper that starts and `cfab sessions` remove them, after a check
  that the process is gone.

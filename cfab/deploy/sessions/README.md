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

## 4. Messages between a window and a helper

A program connects to the Unix socket the record or the live file names. The helper checks the peer's user before it
reads anything, and closes a connection of another user without a byte.

### Frames

One type byte, the payload's length as a four-byte big-endian number, the payload. The largest payload is 1 MiB; a
longer length ends that connection. Unknown types are skipped by their length.

| Type | Direction | Payload |
|---|---|---|
| `J` | both | a JSON object with the message's name in `t` |
| `O` | helper → window | terminal output |
| `K` | window → helper | what the user typed, pasted or clicked. It gives that window control |
| `P` | window → helper | what the terminal sends without the user acting on the session: mouse movement, the wheel, a change of light and dark. It never gives control |
| `A` | window → helper | the terminal's reply to a question that was passed on |

### The opening

The first frame must be `hello`, within 2 seconds. The helper answers `welcome` or `refuse`.

```json
{"t": "hello", "proto": 1, "min_proto": 1, "client": "terminal", "version": "<cfab version>", "role": "drive",
 "cols": 120, "rows": 40, "px": [1200, 800], "history": true, "any_size": false, "facts": {}}
```

```json
{"t": "welcome", "proto": 1, "session": "3f9a1c0b7d2e4f68", "agent": "claude", "version": "<cfab version>",
 "features": [], "cols": 120, "rows": 40, "registered": true, "status": {}}
```

```json
{"t": "refuse", "reason": "proto", "message": "<text>", "proto": 1, "min_proto": 1}
```

- `role`: `drive` shows and types; `watch` shows only, never gets control and is never asked anything; `control` gets no
  output and sends commands. `history`: the window wants the kept output before the picture. `any_size`: the window can
  draw a screen larger than itself, so it is never parked. A `control` connection needs no size.
- **Versions.** Both sides use the lower of the two `proto` numbers, when it is not below either `min_proto`. Otherwise
  the helper sends `refuse`. A new message, field or entry in `features` does not raise `proto`; only a change an older
  side would misread does. `min_proto` stays 1 as long as a session started by such a version can still be running.
- A second `hello` is ignored. Unknown messages and unknown fields are ignored in both directions.

### Messages

| `t` | From | Meaning |
|---|---|---|
| `hello` | window | the opening; also sent by a `control` connection |
| `size` | window | its size, `cols`, `rows` and `px`; also after a resize |
| `facts` | window | `facts` about its terminal (below); `complete` when no more will come |
| `focus` | window | its terminal gained or lost focus |
| `pause` | window | stop sending output: something else is on its screen |
| `resume` | window | draw again |
| `take_control` | window | take control without any input |
| `leave` | window | it goes, on purpose; a session that is not registered yet registers |
| `event` | control | from an agent's hook: `event`, `conversation`, `source` |
| `record_changed` | control | somebody wrote the record; the helper writes its own fields |
| `list_requested` | control | open the list in the window that typed; answered with `list_opened` |
| `info` | control | answered with `info` |
| `end` | control | end the agent, `by` says who asks; answered with `ending` |
| `welcome` | helper | the connection is open |
| `refuse` | helper | there is no common protocol; the connection ends |
| `size` | helper | the session's size changed |
| `parked` | helper | this window is too small for the session, whose size is in `cols` and `rows` |
| `unparked` | helper | it fits again |
| `status` | helper | the status changed; `status` as in the record |
| `windows` | helper | `open` and `last_input_at`; at most once a second |
| `ask` | helper | a question to pass on to this window's terminal: `kind` and its `text` |
| `open_list` | helper | show the list |
| `suspend` | helper | the agent suspended itself: suspend this window |
| `notice` | helper | show one line, `text` |
| `exit` | helper | the agent is gone: `code`, `signal`, and `how`, `ended` or `unexpected` |
| `list_opened` | helper | `opened`: whether a window shows the list |
| `info` | helper | `status`, `windows`, `cols`, `rows`, `conversation`, `registered` |
| `ending` | helper | the agent was told to stop |

Listing needs no message: it reads records. No message holds a file descriptor, a pid the other side must act on, or a
path that must exist on both sides, so the same messages can be carried over another connection.

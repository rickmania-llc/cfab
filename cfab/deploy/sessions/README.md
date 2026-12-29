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
- `agents/<agent>.json` exists while the agent's hook is silent: `{"agent", "silent_since", "session"}`. A helper writes
  it when a session began three turns without any contact from the hook, and removes it with the next contact.
- A socket path longer than the system allows counts as "cannot start".
- The record carries the socket's path, so a reader with other XDG variables still finds the helper.
- A session's ID is 16 lowercase hexadecimal characters.

## 2. The record

```json
{
  "record_version": 1,
  "id": "3f9a1c0b7d2e4f68",
  "revision": 12,
  "name": "Alerts planner",
  "given_name": "Alerts planner",
  "cfab_name": null,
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
- `name` is what lists show: the name the user gave last, in CFAB or in the agent, or else one made from the type and the
  work, such as `planner: stock-alerts`. `given_name` is the one from the agent (`/rename` in Claude Code). It is `null`
  without one, and in records of versions before 1.0.3 it is missing. A name the agent made up by itself is never stored.
- `cfab_name` is the name from `cfab sessions rename` or the desktop app: `{"name": "Cart bot", "over": null}`, or `null`.
  `over` is the `given_name` at that moment. The name counts while `given_name` is missing or equal to `over`; a later,
  different name of the agent wins, and the key becomes `null`. Compare all the same, because a helper of 1.0.3 leaves the
  key behind.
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
- **No message text,** no terminal titles, no names the agent made up, and no other argument or variable of the agent.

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
| `given_name`, and `name` with it | the helper, and whoever lists or names the sessions |
| `cfab_name`, and `name` with it | `cfab sessions rename`; whoever takes over a newer `given_name` clears it |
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
| `P` | window → helper | what the terminal sends without the user acting on the session: mouse movement, the wheel, a change of light and dark, and gained or lost focus, which the `focus` message says as well. It never gives control |
| `A` | window → helper | the terminal's reply to a question that was passed on |

### The opening

The first frame must be `hello`, within 2 seconds. The helper answers `welcome` or `refuse`.

```json
{"t": "hello", "proto": 1, "min_proto": 1, "client": "terminal", "version": "<cfab version>", "role": "drive",
 "cols": 120, "rows": 40, "px": [1200, 800], "history": true, "any_size": false, "facts": {}}
```

```json
{"t": "welcome", "proto": 1, "session": "3f9a1c0b7d2e4f68", "agent": "claude", "version": "<cfab version>",
 "features": ["requests"], "cols": 120, "rows": 40, "registered": true, "status": {}}
```

```json
{"t": "refuse", "reason": "proto", "message": "<text>", "proto": 1, "min_proto": 1}
```

- `role`: `drive` shows and types; `watch` shows only, never gets control and is never asked anything; `control` gets no
  output and sends commands. `history`: the window wants the earlier lines before the picture; a `watch` window gets
  none. `any_size`: the window can draw a screen larger than itself, so it never limits the session's size and is never
  parked. A `control` connection needs no size.
- **The order:** `welcome`, then `size` when this window changed the session's size, then the earlier lines, then the
  settings and the picture. The earlier lines are the finished ones, as text with its colours and links, not the output
  as it came: what the agent drew over is not in them, and they wrap at the window's own width.
- **The session's size** is the largest that every `drive` window can show: the fewest columns and the fewest rows
  among them, whoever types. It is worked out again when such a window comes, goes or changes its size, and it stays
  when the last one goes. A `watch` window does not count, and is parked while it is smaller than the session.
- **Versions.** Both sides use the lower of the two `proto` numbers, when it is not below either `min_proto`. Otherwise
  the helper sends `refuse`. A new message, field or entry in `features` does not raise `proto`; only a change an older
  side would misread does. `min_proto` stays 1 as long as a session started by such a version can still be running.
- **`features`** names what a helper can do beyond protocol 1. `requests` stands for everything under "Requests" below. A helper
  without it is asked for none of it: its agent's requests stay in the terminal.
- A second `hello` is ignored. Unknown messages and unknown fields are ignored in both directions.

### Messages

| `t` | From | Meaning |
|---|---|---|
| `hello` | window | the opening; also sent by a `control` connection |
| `size` | window | its size, `cols`, `rows` and `px`; also after a resize |
| `facts` | window | `facts` about its terminal (below); `complete` when no more will come |
| `focus` | window | its terminal gained or lost focus: `focus` is true or false |
| `pause` | window | stop sending output: something else is on its screen |
| `resume` | window | draw again |
| `take_control` | window | take control without any input |
| `leave` | window | it goes, on purpose; a session that is not registered yet registers |
| `event` | control | from an agent's hook: `event`, `conversation`, `source` |
| `request` | control | from an agent's hook: the agent asks its user (see "Requests"). The connection stays open and belongs to this request |
| `work` | control | from an agent's hook: news of the agent's work that asks for no answer, by `event` |
| `reply` | control | `text` for the prompt of an agent that waits for nothing else; answered with `answered` |
| `files` | control | answered with `files` |
| `answer` | control | the user's `answer` to the `request` with this ID; answered with `answered` |
| `record_changed` | control | somebody wrote the record; the helper writes its own fields |
| `list_requested` | control | open the list in the window that typed; answered with `list_opened` |
| `info` | control | answered with `info` |
| `end` | control | end the agent, `by` says who asks; answered with `ending` |
| `follow` | control | tell this connection the state now and whenever it changes, with `live` |
| `welcome` | helper | the connection is open |
| `refuse` | helper | there is no common protocol; the connection ends |
| `size` | helper | the session's size changed |
| `parked` | helper | this window is too small for the session, whose size is in `cols` and `rows`. Helpers of 1.0.1 also send it to `drive` windows |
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
| `held` | helper | the helper has the `request`, and its hook may wait |
| `decision` | helper | the `answer` to the `request`, or null: the agent asks in its terminal |
| `files` | helper | the `files` that were written since the agent's start, `since`: `path`, `count` and `at` of the latest 500 |
| `answered` | helper | what became of an answer or a reply: its `id`, `is_sent`, and `why` not |
| `live` | helper | the whole state for a follower: `status` as in the record, `requests`, `agents`, `at` and `last_input_at`. At most every 100 ms, and to nobody who has not sent `follow` |

**`at`** says whether somebody is at the session: a `drive` window has told that it has the focus, or a `K` frame came
from it within the last 30 seconds. A window that has told nothing yet does not count, and `pause` clears what it has
told, until its next report or key. What the agent hears of the focus is worked out apart from this.

Listing needs no message: it reads records. No message holds a file descriptor, a pid the other side must act on, or a
path that must exist on both sides, so the same messages can be carried over another connection.

### Requests: what the agent asks its user

Claude Code runs the hook of `PermissionRequest` while its own prompt stands in the terminal and works. The hook gives
the request to the helper and waits; whichever comes first, a key in the terminal or an answer over the socket, is taken.

```json
{"t": "request", "request": "0123456789abcdef", "kind": "permission", "tool": "Bash", "of": null,
 "input": {"text": "npm run build", "about": "command"}, "conversation": "c-1"}
```

```json
{"t": "answer", "request": "0123456789abcdef", "answer": {"allow": true}}
```

- `kind` is `permission` or `question`. `of` is null for the main agent, else `{"id", "type"}` of a helper agent.
- **`input`** has one form for all agents. For a permission `{"text", "about"}`: the whole command or change, and
  `command`, `edit`, `plan` or `other`. An `edit` is the file's path in the first line, then lines behind `-` and `+`,
  and lines that begin with `@@` for what those do not show: which of several places, that a cell is deleted or
  replaced, that a text becomes the whole file or that the file becomes empty. A `command` that is to run outside the
  sandbox or in the background has a first line in brackets that says so.
  For a question `{"questions": [{"header", "text", "choices": [{"label", "about"}], "several"}]}`.
- **An answer** is `{"allow": true}`, `{"allow": false}` or `{"questions": [{"choices": [0, 2], "own": null}]}` with one
  entry for each question: numbers of choices, or own words of at most 4000 characters. Any other is not sent. A tool's
  input never comes back over the socket: the hook keeps it.
- In `live` a request is `{"request", "kind", "input", "of", "since", "can_answer", "why"}`. `why` it cannot be answered
  from outside: `too_long`, `at_desk` (it was let go for the terminal) or `no_way`.
- `why` in `answered`: `over`, the request has ended; `unclear`, the answer does not fit it, or the prompt did not hold
  exactly the reply that was typed, and it was not sent; `typed`, somebody typed or clicked meanwhile; `not_shown`, the
  screen does not show what the next key is for; `busy`, the agent works or something else is being typed.

**What is held.** A request of the main agent, whether or not anybody follows: its prompt works meanwhile. The hook waits
only when `features` has `requests` and `held` came within its usual limit.

**A helper agent's request** is another matter: while its hook waits the terminal shows nothing. So it is held only while
somebody follows and nobody is at the session, and the helper then says `waiting` itself, in `status`, `info`, `live` and
the record. When the last follower leaves or somebody comes, all of them are let go. What was asked stays in `live` with
`at_desk` until the agent's prompt has come and gone, and the waiting is told on until that prompt comes, for at most a
second. Such a request also ends with its helper agent.

**When it is let go.** The agent was reported as blocked and is not any more; a newer request of the main agent; a new
turn or the end of the turn; the end of the hook. The hook then ends without a word. It also does so when its connection
closes, on `SIGTERM`, and within 5 seconds after its agent is gone. The first answer wins.

**Helper agents** stand in `agents` of `live`: `{"id", "type", "title", "since"}`. The agent's hooks tell their start and
stop with `work`, its status reports their titles. The end of a turn drops those that no longer run in the background,
and all are gone when the session is idle, begins another conversation or ends.

**A plan** cannot be approved from outside. Its hook only tells `work` with the `event` `tool`, and with the report
`blocked`, in either order, the plan becomes a request with `why` `no_way`.

**Antigravity** has no hook that waits. Its hook before a tool tells the call with `work`, and its report `blocked` says
what it waits for; the call that fits its kind and text, whichever came first, becomes a request until the agent waits
for something else. A report that is cut can fit several calls. One that it names in full goes first, then those after
the last card and the last report of `working`; if there are still several, the request has no input and `why` is
`no_way`. When a call that comes later fits better, the request is over and a new one takes its place.
Commands and questions of the main agent are answered by keys in the agent's own card: digits, Enter and Escape. The
helper types only while the card with exactly this question or command stands on the normal screen, and nobody has
pressed a key since it opened. Of a command that the card cuts, at least 120 characters have to be there, and no other
command of the turn may begin with them. It looks at the screen after every key, for at most 2 seconds, and stops when
something else comes.

**A reply** is typed when the agent has reported that it is idle, nothing is asked, the normal screen is shown, and no
window has typed since the user's last message; keys that answered a question do not count, except a lone Escape. Enter
follows only when the prompt holds exactly the reply, within a second. The prompt is the row of the cursor. Claude Code
leaves the cursor in an empty row below its prompt, so there it is the nearest prompt above.

**Sizes.** An input above 256 KiB, as it is encoded, is left out: `input` is null and `why` is `too_long`. The requests of
one `live` stay below 768 KiB; the later ones then come without input.

**Privacy.** What a request says, a title and a file's path stay in memory. Of a file's content the hook tells nothing. No record, live file or log has any of it.

## 5. Questions the agent asks the terminal

The helper answers every question the agent asks, strictly in the order asked, so there is one answer whether no window,
one or ten are attached. Questions are taken out of the output, so no window's terminal answers by itself.

The window in control collects **facts** by asking its own terminal once, when it attaches, the primary device
attributes last: they mark the end. What has not arrived after 1 second counts as "not supported". It sends them as
`facts`, an object with the terminal's own replies as text (`background`, `foreground`, `cursor_colour`, `attributes`,
`secondary`, `version`), `keyboard` and `status` when it supports the keyboard protocol and status reports, and `modes`,
the numbers of the modes it knows. The size in pixels is the `px` of `hello` and `size`.

| Question | Answer |
|---|---|
| Primary attributes `CSI c`, secondary `CSI > c`, name `CSI > q` | the terminal's own reply, unchanged. With no fact: `CSI ? 62 ; 22 c` for the primary, none for the others |
| Colours: `OSC 10`, `11`, `12` with `?` | the terminal's own reply; none when it gave none |
| Keyboard protocol `CSI ? u` | when the terminal supports it, the flags the *agent* has set in this session; else none |
| Modes `CSI ? n $ p` | from the state the helper tracks, when the terminal knows the mode; else "not recognised" |
| Status reports `OSC 7501 ; ?` | always supported: `OSC 7501 ; ?:states=idle,working,done,blocked,error:kinds=permission,question,auth`. Without the `?:` the agents send no reports |
| Ready `CSI 5 n` | `CSI 0 n` |
| Size: `CSI 14 t`, `16 t`, `18 t` | from the session's size; `14` and `16` get none without the size in pixels |
| Cursor position `CSI 6 n`, terminal capabilities, palette colours, graphics support, reading the clipboard | passed on to the window in control with `ask` and answered in its turn; skipped after 1 second, or at once with no window. Cursor position with no window: `CSI 1 ; 1 R` |

- A question whose fact is still on its way holds back the answers behind it, not the agent's output.
- With no window attached, the facts of the last window in control are used.
- A window that gets control sends its facts. When the agent asked to be told about light and dark (mode 2031), a change
  is passed on to it.
- **Focus reports.** A terminal window switches mode 1004 on in its terminal while it shows a session and off when it
  puts the terminal back, whatever the agent does, unless the terminal answered that it does not know the mode. The
  window takes every switch of this mode out of the output it writes, and the agent gets reports from the helper only
  while it has the mode on itself.
- Writing to the clipboard goes to the window in control only. Status reports go to windows whose terminal knows them.

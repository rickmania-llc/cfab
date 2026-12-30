# CFAB Desktop

The desktop app for CFAB: an Electron shell around the `cfab` command, with a React interface. It shows
the planning board, code maps, factory runs and diffs, and runs your agents in built-in terminals.

This folder is self-contained, with its own `package.json`, `electron.vite.config.ts` and
`electron-builder.yml`.

## Development

You need Node.js with npm, and a toolchain that can compile node-pty, which has no prebuilt binaries:

- **Linux:** `make`, `g++` and `python3`.
- **Windows:** Visual Studio Build Tools with "Desktop development with C++".

```bash
npm ci
npm run dev
```

| Command | What it does |
|---|---|
| `npm run dev` | Starts the app and reloads it as you edit |
| `npm run build` | Bundles the app into `out/` |
| `npm run typecheck`, `npm run lint` | The type check and the linter |
| `npm run harness:system` | Logic checks of the system layer: which `cfab` the app runs, account setup, About |
| `npm run harness:roadmap` | Logic checks of the roadmap views |
| `npm run harness:sessions` | Logic checks of the sessions: reading the records, views, starting, ending |
| `npm run harness:bots` | Logic checks of what the app shows of the bots: words, faces, groups, requests and answers, the next step, runs, the desk, the Floor, notifications, the question before quitting, Settings |
| `npm run harness:backlog` | Logic checks of the backlog: its bots, reads, table, comparisons and the first fill. Some run the `cfab` of this repository on a store made for them |
| `npm run build:linux` | A `.deb` and an AppImage without the bundled `cfab` command |
| `npm run build:win` | A Windows installer; run it on Windows |

The harnesses run in plain Node and start no agent and no helper. Where one needs the helper of a held session, a
made-up one inside the harness answers. The checks of the model lists run small shell scripts from a throwaway folder in
place of an agent's program.

node-pty is a native module, so each package has to be built on its own operating system. Only Linux is
built and tested. The Windows and macOS settings in `electron-builder.yml` are there as a starting point.

### Versions

electron-vite 5.0.0 with Vite 7.3.6, Electron 43.0.0, React 19.2.7, TypeScript 5.9.3, node-pty 1.1.0,
electron-builder 26.15 and @electron/rebuild 4.1.0. Vite 8 and electron-vite 6 are not supported yet.

## The installable package

`packaging/build-deb.sh` builds the full `.deb`, and `packaging/install-deb.sh` builds and installs it.
Both work from a **committed** ref (`HEAD` by default) in a build folder of their own, so uncommitted
changes are never included and a running `npm run dev` isn't disturbed. See
[packaging/README.md](../packaging/README.md).

- **What it installs.** The app in `/opt/CFAB Desktop/`, a frozen `cfab` command inside its resources with
  `/usr/bin/cfab` linking to it, the search model, a `/usr/bin/cfab-desktop` link, a menu entry and an
  AppArmor profile. The install sets up the account that ran it, and the app sets up any other account at
  its first launch. Remove it with `sudo apt remove cfab-desktop`.
- **Versions.** The package, the app and the command share one version, `MAJOR.MINOR.BUILD`. `VERSION` at
  the top of the repository holds `MAJOR.MINOR`, and git tags hold the build number. `package.json` keeps
  the placeholder `0.0.0-dev`.
- **Quit the app before you upgrade.** `install-deb.sh` stops if it is running. Held sessions keep running
  when the app quits. Plain shells, Codex and other sessions that the app holds itself end with it.

## How the app behaves

- **Which `cfab` it runs.** The packaged app runs the command in its own resources, never one from `PATH`,
  and puts that folder first on the `PATH` of every terminal and agent it starts. A development run uses
  `cfab` by name; set `CFAB_DESKTOP_CLI=/abs/path` to make it use another one as if it were bundled.
  `claude` and `git` are found on the `PATH` the app was started with.
- **Bots.** Every agent session on the account is a bot, also one that was started in a terminal. The page **Bots**
  has three views. **Crew** lists them, those that need you first. What a bot has finished stays under **Finished** until you set it to
  resting. A question or a request for permission is answered on
  the bot's card, and a finished run waits there for its review. The **Floor** shows the features of each epic from idea
  to done, in the column of what is stored of them, with the bots on their cards. The **Wall** shows the screens side by
  side. **Send a bot** starts one for a job, with or without its work.
- **The desk.** A face says which job a bot has and how it stands. A click on it opens the bot at full size over the
  pages, which stay as they were. Beside its terminal is what it works on: the document, the run, the test results or how
  far an index is, and also the files it touched and earlier bots on the same work. The side can be made wider or hidden.
  In a window with less than 800 px for both, a button shows it over the terminal.
  **Back**, **Leave it running**, `Shift+Esc` or a second click on its face in the right bar returns to the pages. `Esc` alone goes to the agent.
  A bot without a terminal, because it stopped or is not connected, leads to its card on the page Bots instead.
  A face on an epic, a feature, a roadmap or in a graph opens a small card first, which can answer the bot too.
  The right bar has a face for each bot that has not ended, and for an ended one the app held itself, which can be
  restarted there. Those that need you are on top, and the order holds while you point at it. A full frame marks the open
  one, a dashed frame one that is open in another window.
- **The backlog.** A project's page has a tab **Backlog** with its open bugs, fixes and vulnerabilities. Items can be added,
  sorted, dismissed, joined, written as Markdown, checked by a bot in the code of today, and planned as a feature. A run
  and a feature have a tab with the items they fix or found. A list from somebody else is compared with the backlog, and
  past runs can fill an empty one: both are shown first, and nothing changes until you accept.
  The backlog is read through the CLI, never from the store's files, and every change goes through it too. With a `cfab`
  that has no `backlog counts` the tab says so, and nothing else of it appears. The app keeps only how you last looked at it.
- **Sessions and quitting.** Claude Code and Antigravity agents that the app starts are held by the session helper, as
  those of a terminal are. Closing a view or quitting the app leaves them running, and they are in the list when the
  app is opened again, also after a crash. When something would end with the app, it asks first. **Settings >
  Sessions** turns this on and off, like `cfab sessions on` and `cfab sessions off`. Without the helper the app holds
  the agent itself.
- **Copy and paste in a terminal.** `Ctrl+C` copies what is selected, and interrupts when nothing is. `Ctrl+Shift+C` and
  `Ctrl+Insert` only copy. `Ctrl+V`, `Ctrl+Shift+V` and `Shift+Insert` paste; without text in the clipboard `Ctrl+V` goes
  to the agent, which may take a picture. The right mouse button has a menu for it. When an agent uses the mouse itself,
  hold Shift to select.
- **What it writes.** The app writes no session record. It ends and names held sessions through `cfab sessions`, and
  keeps in `bots.json` in its own folder which stops you have seen or set to resting, which finished runs you dismissed, and how the bots
  stood when you last left Crew.
- **Settings.** The installed app and `npm run dev` share `~/.config/cfab-desktop/`, and nothing stops both
  from running, so don't run them together. For a separate run, pass
  `cfab-desktop --user-data-dir=/path/to/folder`.
- **Another data folder.** When Settings names a folder other than `~/.cfab`, that is the one the app checks
  and sets up. It never migrates an older, unbranched folder by itself: About offers **Set up now**.

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="logos/cfab-wordmark-dark-transparent.svg">
    <img src="logos/cfab-wordmark.svg" alt="CFAB" width="420">
  </picture>
</p>

CFAB is a workbench for building software with coding agents. It gives agents a lasting memory of your
code, turns an idea into a written plan, runs that plan with a team of agents, and then helps you review
what they did.

It works with the agent you already use in the terminal: Claude Code, Codex or Antigravity. There is a
command-line tool, a set of skills for the agent, and a desktop app that shows it all in one place.

> **Status:** 1.2. Tested on Ubuntu 22.04, 24.04 and 26.04.

## How it works

| Layer | What it does | How you use it |
|---|---|---|
| **Knowledge** | Maps a repository folder by folder, and records its systems and how projects connect. Agents search this instead of re-reading your code every time. | `/cfab-index`, `/cfab-knowledge` |
| **Planning** | Takes an idea from a feature description, through requirements, to a plan with a list of checkable requirements. Larger topics can be researched first. | `/cfab-planner` |
| **Factory** | Carries out a plan in a separate git worktree: builds it test by test, inspects the result for bugs, fixes what it finds, and can test the running product. | `/cfab-factory` |
| **Review** | Walks you through what is left for a person: failing cases, open decisions and the final sign-off. | `/cfab-review` |
| **Backlogs** | Keeps a per-project list of the bugs, fixes and vulnerabilities that runs and reviews find but do not fix. Checks them against your code, turns them into planned features, and compares them with a list from someone else. | `/cfab-backlog` |

Everything is kept as plain files in `~/.cfab`. Agents read and write them through one command, `cfab`,
which keeps the files consistent with each other.

## Requirements

- Linux. The packaged app is built for Ubuntu 22.04, 24.04 and 26.04 on 64-bit Intel or AMD (amd64).
- git and Python 3.10 or later. The Codex support needs Python 3.11.
- At least one of Claude Code, Codex or Antigravity, installed and signed in.

The desktop app has build settings for Windows and macOS, but neither is packaged or tested.

## Install

### Desktop app and command line

Download the `.deb` and `SHA256SUMS` from the [latest release](https://github.com/rickmania-llc/cfab/releases/latest).
It holds the app, the `cfab` command and the search model. In the folder you saved them to:

```bash
sha256sum -c SHA256SUMS                  # checks that the download is complete and unchanged
sudo apt install ./cfab-desktop_*_amd64.deb
```

Your account is set up during the install.

### Command line only

This needs git and [pipx](https://pipx.pypa.io):

```bash
git clone https://github.com/rickmania-llc/cfab.git
cd cfab
pipx install ./cfab/cfab-cli
cfab model fetch    # downloads the search model, about 90 MB
cfab setup
```

`cfab setup` creates `~/.cfab` and adds the skills to each agent it finds. Run it again after you install
another agent. `cfab setup --check` tells you whether anything is missing or out of date.

### Building the `.deb` yourself

From a clone of this repository, this builds the same package and installs it:

```bash
packaging/install-deb.sh
```

It needs Docker, Node.js with npm, and a C++ toolchain. [packaging/README.md](packaging/README.md) has the details.

## Your first run

Start a new agent session after installing, so it picks up the skills. The commands below are for Claude
Code. In Codex, type `$` instead of `/`; `/cfab-index` is not available there.

1. **Map your code.** Open the agent in your repository and run `/cfab-index`. It shows what it will read
   and waits for your go-ahead.
2. **Plan something small.** Run `/cfab-planner` and say what you want, one step at a time:

   ```text
   Create an epic for account settings
   Create a feature for changing your email address
   Create the RD for that feature
   Create the plan for that feature
   ```

   An epic groups related work. An RD is the requirements document that the plan is written from. Read
   each one before you go on: the factory builds what the plan says.
3. **Build it.** Run `/cfab-factory run <feature>/<plan>`. It asks which branch to start from and what to
   call the new one, then works through the plan on its own.
4. **Review it.** Run `/cfab-review`. The work is on its own branch, and merging it is up to you.

The desktop app shows the same epics, plans, code maps and runs, and has terminals for your agents.

### Before you start a run

- A run starts many agents, which edit files and run commands in the worktree with the permissions you
  give your agent.
- It can use a lot of tokens. The cost it records is an estimate.
- Tell CFAB how to lint, type-check and test the project first: the desktop app has a test configuration
  for each project. Without one, a run has fewer ways to check its own work.

## Sessions

CFAB can hold your Claude Code and Antigravity sessions. A held session goes on when its terminal closes or the
connection to the computer is lost, and you can open it again from any other terminal, or in several at once.

- **Turning it on.** `cfab setup` asks whether it may add one marked block to your shell's start-up file
  (`~/.bashrc` or `~/.zshrc`). `cfab sessions on` asks again later. Then open a new terminal and start `claude`
  or `agy` as always.
- **Going to a session.** `cfab sessions` lists what runs, those that wait for you first. Enter opens one. Inside a
  session, `/cfab-sessions` opens the same list. `cfab sessions open NAME` goes there directly. A session that is open
  in several terminals is drawn at the size of the smallest.
- **In the desktop app.** The page **Bots** shows every session on the account and what it works on, also those started
  in a terminal. Open one there, watch several on the **Wall**, answer, name, end or reopen them. The Claude Code and
  Antigravity agents you start in the app are held too while sessions are on, so they go on when you quit it. Codex, and
  whatever the app has to hold itself, ends with the app, which asks first.
- **Leaving.** Close the terminal, or press Ctrl+\. The session goes on once you have used CFAB in it, or left it with
  the shortcut. `cfab sessions config --leave-key KEY` changes the shortcut.
- **Ending.** Leave the agent as always, or `cfab sessions end NAME`.
- **Opening an ended one again.** `cfab sessions --ended` lists them, and `cfab sessions open NAME` starts the agent
  in the same folder with the same conversation. What the agent had running in the background, unsent text and
  permissions given for that run do not come back. `cfab sessions remove NAME` takes one off the list; the agent keeps
  the conversation.
- **The name.** Name a session in Claude Code with `/rename`, and the list shows that name, also after it has ended.
  Without one, it is named after what you do in it. `cfab sessions rename NAME NEW_NAME` names any session, and `--none`
  in place of the new name takes that name away. The name you gave last counts.
- **The work.** Each session is linked to what you do in it. `cfab sessions link NAME --feature EPIC/FEATURE` corrects
  it.
- **Turning it off.** `cfab sessions off`, the switch in the app's **Settings > Sessions**, or
  `CFAB_SESSIONS=off claude` for one start.

A session ends when your last login on the computer does. If you only reach it over SSH and want a session to outlive
a lost line, run `loginctl enable-linger` once. `cfab doctor` says what is wrong when something does not work.

## Your data

- Your maps, plans and run records stay in `~/.cfab` on your machine. CFAB has no server, account or
  telemetry. The agents you use send what they read to their own providers, as they always do.
- A session's record holds its name, folder, linked work, status and times, and never what you or the agent wrote. The
  records are in `~/.local/state/cfab/sessions/records`.
- CFAB downloads the search model once. A run's `diff.html` loads its styling from a public CDN when you
  open it in a browser.
- `cfab export` writes your knowledge and plans to a file, and `cfab import` reads it back in. Project backlogs live in `~/.cfab/backlogs/` and are left out of knowledge, planning and epic exports; use `cfab export --full` (with `--encrypt` when vulnerabilities are present) to include them in a full backup.

## Removing it

```bash
cfab setup --remove          # first: takes out the skills, agents and start-up line; your data stays
sudo apt remove cfab-desktop # if you installed the .deb
pipx uninstall cfab-cli      # if you installed the command line only
```

`cfab setup --remove` comes before the package is removed, because it needs the `cfab` command. Sessions that run go
on; end them first with `cfab sessions end` if you do not want that.

Delete `~/.cfab`, `~/.cfab-branches` and the session records in `~/.local/state/cfab/sessions` as well if you no longer
want your data.

## What's in this repository

| Folder | What it holds |
|---|---|
| `cfab/cfab-cli/` | The `cfab` command (Python) |
| `cfab/branch-lib/` | Branches of the `~/.cfab` data: separate copies you can switch between |
| `cfab/deploy/` | The skills, agents and templates, and the Codex and Antigravity versions of them |
| `cfab-desktop/` | The desktop app (Electron, React, TypeScript) |
| `packaging/` | Builds and checks the `.deb` |
| `logos/` | The CFAB logos |

## Development

Run these from the top of the repository:

```bash
python3 -m venv cfab/cfab-cli/.venv
cfab/cfab-cli/.venv/bin/pip install -e 'cfab/cfab-cli[dev]' -e 'cfab/branch-lib[dev]'
source cfab/cfab-cli/.venv/bin/activate

(cd cfab/cfab-cli && pytest)                                    # the command line
(cd cfab/branch-lib && pytest)                                  # branches
(cd cfab/deploy/cfab/templates/factory && pytest)               # the factory's bookkeeping
python -m unittest discover -s cfab/deploy/tests -p 'test_*.py' # skills, agents and adapters
```

For the desktop app:

```bash
cd cfab-desktop
npm ci
npm run dev
npm run typecheck
```

See [cfab-desktop/README.md](cfab-desktop/README.md), [cfab/deploy/README.md](cfab/deploy/README.md) and
[packaging/README.md](packaging/README.md) for more.

## Licence

Copyright 2026 Rickmania LLC. Licensed under the [Apache License 2.0](LICENSE).

The packaged app includes the search model
[all-MiniLM-L6-v2](https://huggingface.co/sentence-transformers/all-MiniLM-L6-v2), which has its own Apache
2.0 licence in [packaging/model](packaging/model).

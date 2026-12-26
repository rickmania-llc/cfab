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
| `npm run build:linux` | A `.deb` and an AppImage without the bundled `cfab` command |
| `npm run build:win` | A Windows installer; run it on Windows |

The harnesses run in plain Node and start nothing.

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
- **Quit the app before you upgrade.** `install-deb.sh` stops if it is running. Terminal sessions end when
  the app quits and are not restored; `claude --resume` picks a Claude session back up.

## How the app behaves

- **Which `cfab` it runs.** The packaged app runs the command in its own resources, never one from `PATH`,
  and puts that folder first on the `PATH` of every terminal and agent it starts. A development run uses
  `cfab` by name; set `CFAB_DESKTOP_CLI=/abs/path` to make it use another one as if it were bundled.
  `claude` and `git` are found on the `PATH` the app was started with.
- **Settings.** The installed app and `npm run dev` share `~/.config/cfab-desktop/`, and nothing stops both
  from running, so don't run them together. For a separate run, pass
  `cfab-desktop --user-data-dir=/path/to/folder`.
- **Another data folder.** When Settings names a folder other than `~/.cfab`, that is the one the app checks
  and sets up. It never migrates an older, unbranched folder by itself: About offers **Set up now**.

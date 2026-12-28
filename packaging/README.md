# Packaging

Builds the single `.deb` that installs the whole CFAB system on Ubuntu 22.04, 24.04 or 26.04
(amd64): the desktop app, a frozen `cfab` CLI that needs no Python, and the search model.

## What the deb installs

| Path | What |
|---|---|
| `/opt/CFAB Desktop/` | The Electron app |
| `/opt/CFAB Desktop/resources/cfab-cli/` | The frozen CLI (`cfab` and `_internal/`, with the payload and the model) |
| `/opt/CFAB Desktop/resources/build-info.json` | Version, commit and build date, for the app's About section |
| `THIRD-PARTY-LICENSES.txt` in `resources/` and in `resources/cfab-cli/` | The licence texts of the npm and the Python packages, collected at build time |
| `/usr/bin/cfab` | A link to the frozen CLI, owned by the package |
| `/usr/share/doc/cfab-desktop/copyright` | The licence notice |
| `/usr/bin/cfab-desktop` | The launcher link (electron-builder's default install script) |
| `/var/log/cfab-desktop-setup.log` | What the install script's setup did |

The package is named `cfab-desktop` and depends on `python3` (factory bookkeeping runs under it) and
`libglib2.0-bin` (its `gdbus` sends a notification when the desktop's own service is slow) besides the libraries
Electron needs. After the default install steps, its install script runs
`cfab setup` as the account that ran `sudo apt install` (from `SUDO_USER`, or `PKEXEC_UID`),
with a fixed `PATH` and no profile script of that account. Accounts it cannot reach are set up
by the app at their first launch. A failed setup never fails the install: it prints one line
and writes the log.

## Build requirements

- Docker with a reachable daemon. The CLI is always frozen inside an Ubuntu 22.04 container, so
  the frozen libraries need no newer glibc than 22.04 has.
- git, Node and npm with a C and C++ toolchain (for node-pty), `dpkg-deb`, `objdump`, `sha256sum`.
- Network access on a first build: Docker Hub, the Ubuntu archive, the standalone Python
  download, the Python package index, the model download, the npm registry and electron-builder's
  own downloads (the Electron release for Linux). Later builds reuse the image's dependency
  layer, the model cache, `node_modules` and electron-builder's cache.
- If a VPN or firewall blocks Docker's own network, set `CFAB_DOCKER_NETWORK=host`. The build and
  `tests/container-check.sh` then use the machine's network.

## The three scripts

- **`packaging/build-deb.sh [--ref REF] [--version X.Y.N] [--out DIR]`** builds the deb from a
  committed ref (default `HEAD`; uncommitted changes are not built) and installs nothing. It
  needs no root. It ends with three lines: `path:`, `version:` and `sha256:`. The build folder is
  `$CFAB_BUILD_DIR`, default `${XDG_CACHE_HOME:-~/.cache}/cfab-build`; one build at a time may
  use it, and a second one stops at once. The deb is copied to `--out` (a relative path is taken
  from the current directory), default `debs/` inside the build folder.
- **`packaging/install-deb.sh [--ref REF] [--allow-downgrade]`** builds with `build-deb.sh` and
  installs the result with `sudo apt-get install`. It stops before building when the installed
  app is running or when the version would go down without
  `--allow-downgrade`. An equal version is reinstalled. The package's install script sets the
  account up; nothing else is deployed.
- **`packaging/set-version.sh MAJOR.MINOR`** writes the series into `VERSION` at the repository
  root. It creates no tag and makes no commit.

## Version rules

The product version is `MAJOR.MINOR.BUILD`, shared by the deb, the app, the CLI and its payload.

- `VERSION` holds `MAJOR.MINOR`, read from the commit being built, never from the working tree.
- The build number lives in lightweight git tags `vMAJOR.MINOR.N`. A commit that already carries
  such a tag reuses its highest `N`. Otherwise `N` is one more than the highest tag of that series,
  or `0`. Numbers compare as integers; tags of another series or of another form are ignored.
- The tag is created only after the deb has passed every check, so a failed build uses no number.
  When the tag already exists on another commit, the build fails and reports no deb. Tags are
  never pushed.
- **Test builds:** `--version X.Y.N` uses that number as given and neither reads nor creates a
  tag. Every build made for testing passes it.
- A CLI not built by `build-deb.sh` reports `0.0.0.dev0`; an app that is not packaged shows `dev`.

## What the checks prove

Every build runs these, and any failure fails the build:

- **The frozen CLI, in the 22.04 container** (`freeze/verify-bundle.sh`): `--version` prints the
  product version; `--help` of every command matches the installed-from-source CLI; no
  `factory_bookkeeping` is frozen in outside the payload; the payload matches the package's byte
  for byte, without caches; `BUILD.json` holds the version and the commit; setup works end to end,
  including `run cancel` reaching bookkeeping and the Codex adapter; the packaged model verifies;
  and a semantic search on the fixture knowledge returns a result without falling back.
- **The same CLI on 24.04 without a network** (`tests/cli-smoke.sh`).
- **The deb** (`tests/deb-check.sh`): its control fields, the `/usr/bin/cfab` link, the model
  and licence files, one version in the deb, `build-info.json`, `BUILD.json` and the app; no
  binary needs a newer glibc or libstdc++ than 22.04's; the install script is electron-builder's
  default template followed by the setup block, and the removal script is the default; the
  version orders after the old commit-count numbering.

`tests/container-check.sh --deb NEW.deb --older-deb OLD.deb --release 22.04|24.04|26.04` takes a
finished package through install, offline use, failed setup, an install with no invoking
account, a second account, an upgrade, the old numbering, removal and the CLI's
start-up time, each in a fresh container. It needs Docker and removes every container it starts.
It keeps its test image, labelled `cfab-packaging=check`, for the next run; remove it with
`docker image prune -a --filter label=cfab-packaging=check`.

The unit tests of these scripts run without Docker:

```bash
bash packaging/tests/version.test.sh
bash packaging/tests/install-script.test.sh
bash packaging/tests/install-deb.test.sh
node --test packaging/tests/npm-licences.test.cjs
cfab/cfab-cli/.venv/bin/python -m unittest discover -s packaging/tests -p 'test_*.py'
```

## Removal

`sudo apt remove cfab-desktop` removes the app, the CLI, the model, `/usr/bin/cfab`, the
launcher link and the AppArmor profile. Every account's store, branches, deployed agents and
skills, the app's settings and the setup log stay. Run `cfab setup --remove` first to take the
deployed agents, skills and shared files out.

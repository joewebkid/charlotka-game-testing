# Emulator Test Kit — Charlotka

An English-first, installable Codex skill and standalone test toolkit for
emulators. [Русское руководство](README.ru.md).

Version 0.2 separates the scenario engine from runtime adapters. It supports
the original touchHLE, a pinned HyperHLE-Reborn release, local Charlotka builds,
and other emulators through an explicit JSON driver. It does not merge forks,
modify game binaries, or equate a successful launch with full compatibility.

## Shared installer

[Choose one installation method](https://github.com/joewebkid/codex-skills). Git, Codex CLI, Node.js 22.16+.

```sh
npx github:joewebkid/codex-skills install charlotka-game-testing --en
npx github:joewebkid/codex-skills setup charlotka-game-testing --en
```

Run `setup charlotka-game-testing` for the Python toolkit. Supply your emulator and game separately.

## Install everything with one request

Ask your Codex agent:

> Install joewebkid/charlotka-game-testing using its complete installer, including managed dependencies and self-tests. Do not just copy SKILL.md.

The agent should download this repository's `install.ps1` on Windows, or
`install.sh` on Linux/macOS, inspect it, and run it. No preinstalled Python,
Git, pip, Cargo, Android SDK or administrator account is required for the
**base toolkit**. The installer downloads pinned uv, installs managed Python,
creates a private virtual environment, installs hash-locked Pillow, verifies
the package, runs offline tests, and installs the complete skill folder.
Previous versions are backed up, not deleted. The skill is available on the
next Codex turn. No global PATH, system Python or security settings are changed.

From an already downloaded checkout:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File install.ps1
```

```sh
sh install.sh
```

If the standard Codex skill-installer was used instead, the skill's first
required action is `setup.ps1` or `setup.sh`. That installer only copies files;
it has no dependency-install hook. Copying a skill alone cannot truthfully be
described as installing its Python environment.

## Use it

For silent live gameplay clips with synchronized input and SHA-256 receipts,
see [Recording footage](skills/charlotka-game-testing/references/footage.md).

After installation ask: **Use $charlotka-game-testing to test this emulator.**
Choose a game you own, a target, a scene and a bounded test budget. The agent
prepares required managed tools automatically. It never downloads game IPAs.

Inside the installed skill directory:

```powershell
.\run.ps1 profiles
.\run.ps1 prepare touchhle
.\run.ps1 prepare reborn
.\run.ps1 prepare-adb
```

`run.sh` is the Linux/macOS equivalent. `EMUTEST_HOME` optionally relocates all
managed dependencies and downloads to a dedicated directory. Tools are fetched
when needed; unused multi-gigabyte build toolchains are not installed blindly.

## Adapters, not hardcoded emulator paths

| Adapter | Scope | Boundaries |
|---|---|---|
| `diagnostic` | Charlotka's pointer, virtual gamepad and renderer bridge | Requires compatible hooks; raw renderer frames are not host screenshots |
| `desktop-window` | Unmodified Windows emulator window | Owned PID/foreground guard; mouse/keyboard, not true multitouch |
| `android-adb` | Explicitly selected, unlocked Android device | Home-screen preflight; configured launch intent; no automatic APK replacement |
| `json-driver` | Other emulators/platforms through a versioned local protocol | Explicit authorization and declared capabilities required |

Native external desktop automation is currently Windows-only. Setup, CLI,
JSON drivers and offline tests are cross-platform; macOS/Linux GUI and Android
physical acceptance are not implied by CI success.

## Compare forks

```text
run.ps1 matrix --profile touchhle --profile reborn --scenario scenario.json --app game.ipa --out NEW_RESULTS
```

The two pinned stock releases are downloaded and verified automatically.
Each target gets a separate sandbox, logs, linked screenshots and JSON/HTML/JUnit
reports. A local/custom build can be registered with `register`; a binary not
published by its owner cannot be downloaded by guessing a URL.

Missing capabilities are `blocked`, unverified actions are `needs_review`.
Matrix output explicitly refuses to claim a fair FPS comparison from different
capture paths or unknown settings. A stock build and a build with a test bridge
must be labelled separately.

The existing panel recording, prepared-map exploration and OCR discovery can
also use `--target target.json`. New scenario version 2 is emulator-neutral.
Legacy clickmaps remain supported. [Workflow and formats](skills/charlotka-game-testing/references/workflow.md).

`run.ps1 record`, `explore`, `replay`, `discover`, `selftest`, `evidence` and
`core-gates` route to the corresponding managed tools; no interpreter path
needs to be copied from a report. `doctor` inventories the neutral environment.

The original UIProbe fixture and its source are included for tests without a
commercial game. It is not a game compatibility benchmark.

## What's included

Recording/replay, bounded exploration, Windows text-menu OCR, IPA/Mach-O audit,
isolated smoke/snapshot checks, capability-based adapters, fork matrices,
guest/host paired capture, evidence manifests, log/performance comparison,
optional project core/ARM ABI gates, and offline self-tests.

No games, iOS images, Apple SDK, credentials, personal saves or game screenshots
are distributed. Runtime releases stay in the local cache, not this repository.
Native source-build gates use the selected project's own toolchain and tests:
base setup does not promise to install arbitrary C++/Rust/SDK stacks without
platform-specific prerequisites or elevated access.

[Validation](skills/charlotka-game-testing/references/validation.md) ·
[Runtime/driver contracts](skills/charlotka-game-testing/references/runtime-contract.md) ·
[MPL-2.0](LICENSE). Hashes detect corruption; they do not establish publisher trust.

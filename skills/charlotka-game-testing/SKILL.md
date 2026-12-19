---
name: charlotka-game-testing
description: "Install and operate a self-contained emulator testing toolkit: isolated scenarios, recording and replay, capability-based desktop/ADB/JSON adapters, touchHLE fork matrices, linked screenshots/logs and optional native API gates. Use for emulator testing and toolkit setup, not arbitrary game completion or permission bypasses."
---

# Emulator Test Kit

Use English for code, reports and primary documentation. Russian reading
translations are optional links, not separate command formats.

## Automatic setup comes first

Do not ask the user to install Python, Pillow or ADB manually. Run this skill's
`setup.ps1` (Windows) or `setup.sh` (Linux/macOS). It downloads pinned uv,
managed Python and hash-locked dependencies into a dedicated user-local cache,
verifies the package and runs self-tests. No global installation is needed.
Use `run.ps1`/`run.sh` afterward so the managed interpreter is always selected.
`prepare-adb` automatically fetches official platform-tools when required.

When asked to install the skill with everything included, use the repository's
complete `install.ps1`/`install.sh`, not just the standard skill-installer's
file-copy operation. Preserve old installations in the installer's backup.
Do not describe file copying as completed dependency setup.

If setup is blocked by network restrictions, unsupported architecture, missing
GUI/session, administrator-only components or account authentication, report
the exact blocked stage. Do not weaken verification or claim completion.

## Pick a target and an adapter

1. Establish the app/version, target/device, scene, oracle and time budget.
   Read the selected project's instructions and short checkpoint, if any.
2. `run.ps1 profiles` lists pinned families. `prepare touchhle` and
   `prepare reborn` download verified stock runtimes. `register` records an
   existing local build without changing it. The runtime installer never
   downloads games or merges fork code.
3. Use `diagnostic` only for compatible native hooks; use `desktop-window`
   for stock Windows binaries, `android-adb` for a selected device, or an
   explicitly authorized `json-driver` for another emulator/platform.
   Missing capabilities stay blocked. Check [contracts](references/runtime-contract.md).
4. Choose a frozen scenario, recording, prepared-map exploration or bounded
   text-menu discovery. See [workflow](references/workflow.md), loading only
   the mode you need. Preserve old routes when proposing a new candidate.

## Evidence and comparisons

For requested silent gameplay footage from an owned diagnostic runtime, read
[live clips](references/footage.md). Use run --video only on a reviewed route;
never pass a desktop clip off as Android evidence or a performance benchmark.

Scenario runs and matrices create new isolated output directories. Verify
every relevant transition, not just the last screen. Animation alone is not
proof of input. The image used for coordinates must match the declared capture
space and viewport. Raw framebuffer and host output are different evidence.

Record exact app/build/profile/scenario hashes. Compare forks with the same
input and route, separate runtime directories and explicit stock/bridge modes.
Do not compare FPS across debug/release, unknown conditions or mismatched
capture paths. CI, launch liveness and API tests do not establish playability.
Audio quality and Android visual/input/performance acceptance need a physical
device and an appropriately optimized build.

Panel recording and OCR are bounded tools, not an autoplayer for arbitrary
combat. Independently replay discovered/recorded routes from the same seed
copy. Verify normal save/restart separately from experimental save states.

## Data and device boundaries

Never alter original games, personal saves, production packages, unrelated
dirty files, global PATH or system security/privacy settings as a test shortcut.
Stop only owned processes. Device use needs an explicit serial and authority
to occupy the screen; refuse locked/asleep/busy phones. Do not install/replace
an APK, grant permissions or import private libraries merely because ADB exists.

Do not publish reports or screenshots without authorization. `evidence.py`
links selected attachments and hashes locally; bundles are PRIVATE_UNREVIEWED.
Keep credentials, personal identifiers and game content out of the toolkit repo.

## Finish honestly

Run relevant focused tests, then one serial set of project-required full/ABI
gates for native changes. The optional `core-gates.py` plans by default and
uses the chosen checkout; it does not invent an SDK or approve a game.
Report verified scenes, blocked capabilities, untested areas and evidence
paths. Source-build or platform-access blockers must remain visible.

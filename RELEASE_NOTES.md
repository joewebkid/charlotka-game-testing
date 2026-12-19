# v0.2.1 — silent gameplay capture

Use run --video with a diagnostic target and a scenario with clipStart and
clipSeconds. The recorder writes a silent MP4, wall-clock sampling data, input
timings and a SHA-256 receipt. Captures always require review. No automatic
device control or compatibility ratings. The managed installer now fetches a
pinned FFmpeg wheel on supported hosts (not Windows ARM64).

## v0.2.0 — neutral adapters and managed setup

- English-first skill, CLI and documentation, with Russian reading translations.
- Automatic user-local uv/Python/hash-locked dependencies and optional official ADB.
- Complete installer, package verification, offline self-tests and preserved upgrades.
- Capability-based diagnostic, Windows external, Android ADB and JSON-driver adapters.
- Pinned stock touchHLE/Reborn downloads and isolated scenario/fork-matrix reports.
- Existing recording/exploration/OCR can connect to a neutral target JSON.
- Stock/bridge, raw/host capture, missing capabilities and performance-comparability boundaries remain explicit.

No game, Apple SDK, iOS image or production APK replacement is installed by base
setup. Installing arbitrary native source-build toolchains is not promised.
See references/validation.md for the release's actual acceptance scope.

Local clean managed installation and offline self-tests passed. Eleven new
adapter/installer tests passed, including negative controls and frozen replay.
The original UIProbe passed native bridge input/capture on Windows. Stock
Windows runtime download/CLI probes passed; interactive visual comparison
remains limited by the host window/capture environment, not claimed accepted.

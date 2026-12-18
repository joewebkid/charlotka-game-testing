# Workflow and command reference

[Русский перевод](workflow.ru.md). Run commands inside the installed skill.
On Windows use `run.ps1`; on Linux/macOS use `run.sh`. Setup is automatic and
does not require a preinstalled Python. Managed tools live under EMUTEST_HOME
or the platform's user-data directory.

## Neutral runs and matrices

`profiles`, `prepare touchhle`, `prepare reborn`, `prepare-adb` install only
the selected dependency/runtime. Downloads are version-pinned and verified.
Do not replace a stock runtime with a modified build under the same label.

```
run.ps1 register --profile charlotka --exe EXE --root CHECKOUT --out target.json
run.ps1 run --target target.json --scenario scenario.json --app APP --out NEW_DIR
run.ps1 matrix --profile touchhle --profile reborn --scenario scenario.json --app APP --out NEW_DIR
```

`register --profile custom --adapter json-driver` can register another family;
configure its explicit driver argv/allowDriver fields before use. Android target
JSON requires adapter=android-adb, serial, package, root and a launch argv list
for `adb shell am start`. It does not guess game-library IDs or import URIs.

A scenario version 2 has `scenarioVersion:2`, `window:{width,height}`,
optional `options`/`startupSeconds`, and `steps`. Each step has a unique `id` and
`action`: wait, capture, tap (`at`), hold (`at`,seconds), swipe (`from`,`to`,seconds),
key, or events. Events use atMs/channel/data and must release held inputs.
A checkpoint uses a local `reference` image, optional crop/threshold and
timeoutSeconds. Dimensions must match; automatic coordinate stretching is
rejected. Uniform references require explicit allowUniform=true.

```
{
  "scenarioVersion": 2,
  "window": {"width":320,"height":480},
  "steps": [{"id":"open-menu","action":"tap","at":[150,340],
    "checkpoint":{"reference":"menu.png","threshold":5,"timeoutSeconds":15}}]
}
```

Every run contains report.json, report.html, junit.xml, screenshots, runtime
identity and logs. A missing oracle cannot become verified. Unavailable capture,
wrong geometry or unsupported input becomes blocked. Matrix JSON links each
independent run and does not infer a normalized performance comparison.

## Recording, exploration and discovery

These tools remain available through the managed Python launcher:
`python scripts/testing.py COMMAND ...`. The setup report contains the managed
Python path; agents should use it rather than the system interpreter.

```
testing.py record --target target.json --map ui-map.json --app APP --out NEW_DIR
testing.py explore --target target.json --map ui-map.json --app APP --out NEW_DIR
testing.py discover --target target.json --app APP --out NEW_DIR --timeout 120 --max-states 5
```

`ui_map_version:1` is a map of named visual states/start/goal and permitted
actions. The original [detailed guide](../scripts/harness/dev-docs/testing/README.md)
and [clickmap protocol](../scripts/harness/dev-docs/clickmaps/protocol.md) describe
recorded JSONL, reference crops, OCR anchors and frozen-route checks.

Recording captures panel input, not a global physical gamepad stream. A frozen
route must release all fingers/buttons and center sticks. Explorer routes are
candidates until an independent replay passes all assertions. OCR discovery
currently requires Windows OCR and an installed language model; lack of one is
an environment blocker, not a compatibility failure. Icons and combat need
separate oracles/strategies. JSON-driver capability support is not invented.

## Offline self-test and evidence

`python scripts/testing.py selftest --out NEW_DIR` never contacts a phone.
`--project-root PROJECT selftest --desktop-exe EXE --out NEW_DIR` additionally
checks a project's TestApp. Core tests remain in that project, not a stale copy.

`python scripts/evidence.py --root RESULTS --out NEW_BUNDLE --file report.json
--file scene.png --build EXE --app IPA --note "verified scene"` copies only
explicitly selected files; build/app are hashed, not copied. The manifest links
images and JSON by filenames/SHA-256. No upload is performed. Inspect logs and
images for personal data before publication.

`testing.py audit` audits a local app collection without decrypting/extracting
apps. `sweep` is a Windows liveness smoke, not gameplay approval; new WorkDir
and ArtifactsDir are mandatory. `save-state` uses an isolated seed and null
audio sink; snapshot support blockers are not bypassed. `validate-save` checks
existing evidence. `performance` and `compare-logs` analyze logs without
automatically deciding the cause or compatibility rating.

## Native project gates

`core-gates.py --project-root PROJECT --target-dir CACHE --out NEW_DIR --gate lib
--gate arm32 --gate testapp --gate arm64` produces a command plan by default.
`--execute` runs it serially with one build job. Toolchains/SDK and source
requirements come from the selected project. Base automatic setup does not
install arbitrary native build stacks. Preserve the first failure and do not
start another heavy build while one remains active.

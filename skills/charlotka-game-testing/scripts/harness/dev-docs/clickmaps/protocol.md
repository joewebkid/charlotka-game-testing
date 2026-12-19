# Clickmaps

A clickmap is a replayable record of how to drive one app to a rating
milestone: the launch options, the window size the coordinates belong to, the
waits, and the taps, with a plain-words note of what each step should produce.

They exist because rediscovering a route is the most expensive and least
interesting thing an agent does. Finding that a game's profile slot is at
`(202, 199)` costs a launch, a screenshot, a guess, another screenshot, and a
few thousand tokens of looking at pictures — and it is the same answer every
time. Recording it once means the next run starts by *replaying* and only
spends tokens where the replay stops.

**Try the map before exploring.** If a clickmap exists for the app, or for
another version of it, run `dev-scripts/clickmap.ps1` first. Explore only from
the step where it stopped. This is also the rule for a version bump: a map for
1.0 is usually most of the map for 1.1, and the parts that moved are exactly
what is worth a screenshot.

## Files

- `dev-docs/clickmaps/schema.json` — the format, JSON Schema 2020-12.
- `dev-docs/clickmaps/<slug>.json` — one map per app and tested route.
- `dev-scripts/clickmap.ps1` — the runner. `-Validate` checks a map without
  launching anything.
- `dev-scripts/game-test.py` — panel recording, bounded UI-map exploration and
  verified replay; see [testing without a phone](../testing/README.md).
- `dev-scripts/run-clickmap.py` — unattended Windows runner with renderer captures
  and optional visual checkpoints.

The compatibility report stays the place for narrative: what was tried, what
was ruled out, and why a coordinate is where it is. The clickmap is only the
route. Link the report and map rather than duplicating their steps.

## Replaying

```powershell
.\dev-scripts\clickmap.ps1 -Map dev-docs\clickmaps\jim-and-frank-hd.json `
                           -App "ipas\J & F HD (v1.1) [Cracked].ipa"
```

The runner launches the app, executes each step, captures a frame after every
step into `-OutDir`, and prints one line per step. It exits non-zero if the app
died, and names the step it died on.

A replay drives real synthetic input at the real desktop, so before every tap,
drag or keypress the runner checks that Super Duper is actually in front and, for
pointer steps, that Super Duper is the window under the point. If either check
fails the step fails and nothing is pressed. Treat that failure as a fact
about the machine rather than about the app: something else took the
foreground. Do not remove the check to make a replay finish — a run that
skipped it once left a brush stroke on an unsaved document in another
application.

What it does **not** do is decide whether a step worked. It cannot: `expect` is
prose, and comparing frames is what
`dev-docs/automated-game-testing.md` warns about — a screen that animates on
its own changes between two frames whether or not the tap landed. So the runner
reports, and a human or an agent looks at the captures. That division is
deliberate: the cheap mechanical part is automated, the judgement is not.

## Unattended replay with visual checkpoints

Use Python 3.11+ with Pillow and a Windows build with diagnostic pointer input.
Debug builds include it. For an optimized local build use
`cargo build --release --features desktop-diagnostic-input`.

```powershell
python dev-scripts/run-clickmap.py --map dev-docs/clickmaps/test-app-calayer.json `
    --app tests/TestApp.app --exe target/debug/superduper.exe `
    --out artifacts/test-app-replay-01 --timeout 35 --background
```

The example uses a GUI fixture. See the [packaged test guide](../testing/README.md).
The worker continues after the command returns. It needs a logged-in Windows
graphical session and opens an emulator window. It sends input through the
built-in diagnostic channel and captures frames from the renderer. Leave
the test window alone during the run. Use a new output directory each time.
Each run starts in its own empty sandbox. To replay from a known save, pass
`--sandbox` with a test copy of the `superduper_sandbox` directory. The runner
copies it into the run directory.

Start with an existing map or record taps and swipes as client coordinates.
Run it once to collect numbered PNGs, then choose a stable, distinctive region
from a frame you have visually checked. Put the PNG next to the map and add
the region to the step that should reach it. A checkpoint on a `wait` step
can confirm that it is safe to send the next tap.

```json
{
  "id": "menu-ready",
  "action": "wait",
  "expect": "The Play button is visible",
  "checkpoint": {
    "reference": "main-menu.png",
    "crop": [194, 152, 284, 190],
    "threshold": 10,
    "timeout_seconds": 90
  }
}
```

Choose a crop containing a control or label specific to that screen. The
runner compares it at the same location and capture size. Try the checkpoint
with the intended screen and with a different screen before relying on it.
Add `"capture_source": "eagl"` or `"capture_source": "composition"` at the map
root if a title needs a fixed renderer stage. A checkpoint starts polling
immediately unless its step explicitly sets `settle_ms`. Steps without a
checkpoint use the map's usual settle delay. The unattended runner accepts
Return and Backspace for `key` steps. Save-dependent steps follow
`requires_save_state` based on whether a sandbox seed was supplied. The
`optional` field is an annotation for manual replay.

`report.json` shows the current step while running, then the last executed and
last visually verified steps, screenshot paths, log tails and guest failure
reports if available. The final status and foreground process exit code are
`passed` (0), `needs_review` (2), `timeout` (3), `crashed` (4),
`exited_early` (5), `error` (6) or `cancelled` (130). A run passes when
every executed step has a matched checkpoint. Use `needs_review` captures
to choose a reference or inspect a route with prose expectations only.
`--background` returns the worker PID and report location after launch.

The Python runner also accepts `events` steps with timestamped pointer and
virtual-gamepad input. Groups must release every control. The PowerShell
runner rejects these steps before launching; use Python for recorded routes.
`python dev-scripts/run-clickmap.py --validate --map <path>` checks routes
and reference images without opening an app.

```powershell
Get-Content artifacts/test-app-replay-01/report.json -Raw | ConvertFrom-Json |
    Select-Object status,current_step,last_completed_step,last_verified_step,last_screenshot,detail
```

## Recording a map

Write one whenever a run reaches a rating milestone, in the same commit as the
report. The route is fresh then and never will be again.

Record the coordinates in **client** coordinates, origin top-left. A capture
usually includes the window border and title bar, so a position read off a
screenshot is not a client coordinate — subtract the offset, and say so in
`notes` if the app's own frame capture uses different axes again.

Put in `notes` anything a replayer would otherwise have to rediscover the hard
way. Real examples from existing maps: a Return that only registers as a raw
scancode because SDL never sees a virtual-key-only synthetic press; a title
screen that keeps animating for seconds after a missed tap, so a frame
comparison shows change either way; a press shorter than about 300 ms that one
app does not see at all.

## Saved state is why a replay diverges

The most common reason a good map stops working is that the app now has a save.
A game whose first run offers **New Game** offers **Continue** on the second,
in the same place, and the step after that is a different screen.

Mark those steps with `requires_save_state`, and prefer routes that survive
both. When a route cannot, record the fresh-profile route as the map and note
where a saved game diverges — a replay that finds the wrong screen should say
so rather than click on regardless.

## Reporting a replay

A replay is evidence, and the same rules apply as to any other run: identity
comes from `Super Duper --info`, and a result from a dirty worktree never enters the
database. If a replay of a map recorded at three stars now stops at step 4,
that is a regression and it is filed immediately — with the step id in the
frontier text, which is the most useful thing a later reader can be given.

If a map replays clean, say so in the report's frontier. "Replayed
`jim-and-frank-hd.json` end to end" is a stronger and shorter claim than a
paragraph describing the same clicks.

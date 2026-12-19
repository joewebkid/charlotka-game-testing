# Record real gameplay (diagnostic adapter)

Use a fresh output directory and a reviewed v2 scenario. Supply the user's local
app and diagnostic target. On Windows for example:

    .\run.ps1 run --target probe.json --app path/to/app.ipa --scenario route.json --out take-01 --video --timeout 180

Add a zero-based `clipStart` step index and `clipSeconds` (1–90) to the scenario.
Earlier steps run normally: put a reliable visual checkpoint immediately before
the clip where possible. Starting at that index the remaining steps run during
capture; include enough time for their full duration, settling and driver latency.
Automatic checkpoints during the recording are rejected. Use `--seed` only with
a dedicated disposable test sandbox; it is copied before launch.

Example for an already reviewed 480×320 scene (adapt coordinates before use):

    {"scenarioVersion":2,"window":{"width":480,"height":320},
     "startupSeconds":8,"clipStart":1,"clipSeconds":8,
     "steps":[{"action":"capture"},{"action":"swipe","from":[240,180],"to":[240,260],"seconds":0.65}]}

Check the target's clockwise captureRotation against input orientation.
This is a live renderbuffer/compositor recording, not an Android screen recording.
It does not capture system audio, the microphone or other windows. Use the
packaged encoder on supported hosts (not Windows ARM64). Review gameplay.mp4
before sharing: 30 fps is the encoded timeline, not a measured game frame rate.
clip.json and report.json link the file hash, timing and input. Repeated samples
preserve elapsed time. A successful recording returns needs_review (exit 2);
inspect report.json for actual errors and discard incomplete takes. No rating,
upload, or device operation is implied. Keep runtime folders private.

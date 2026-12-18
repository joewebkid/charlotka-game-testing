# Recording, exploration and replay

[Russian v1 guide](README.ru.md). For version 2 adapters/automatic setup see
[the primary workflow](../../../../references/workflow.md).

Two modes produce the same clickmap v1 replay format: panel recording and
bounded exploration of a prepared state map. Windows OCR discovery can also
build a map from text-menu observations without seed coordinates. These tools
do not automatically solve arbitrary games or infer full compatibility.

## Run

```
testing.py record --map ui-map.json --target target.json --app APP --out NEW_DIR
testing.py explore --map ui-map.json --target target.json --app APP --out NEW_DIR
testing.py replay --map ui-map.json --route route.json --target target.json --app APP --out NEW_DIR
testing.py discover --target target.json --app APP --out NEW_DIR --timeout 120 --max-states 5 --max-actions 12
```

Without --target the historical Windows Charlotka --exe adapter remains available.
Run through the managed Python installed by setup. Interactive record must run
in foreground. Other modes accept --background and leave a bounded worker/report.
Use a new --out every time; optional --sandbox is copied and never used in place.

## UI map version 1

The map has app, window, options/capture_source, states, start, goal and actions.
Each state has reference/crop/threshold/timeout_seconds or OCR anchors.
An action's on list limits where it can be attempted; destination transitions
are discovered, not assumed. Repeated actions, time and state counts are bounded.
Unknown/ambiguous screens stop with evidence. The exported route is verified in
a separate process from the same initial copy; candidates are not silently promoted.

## Recorded events

The panel records its own pointer events and virtual SDL controls, not global
physical input. JSONL can provide timed events directly:

```
{"at_ms":0,"channel":"pointer","data":{"phase":"down","x":150,"y":340}}
{"at_ms":150,"channel":"pointer","data":{"phase":"up","x":150,"y":340}}
{"checkpoint":true}
```

Groups must release fingers/buttons and center sticks. Finger IDs are 0..9;
events are bounded to 10000 and 300 seconds. A backend without multitouch or
gamepad support must reject the corresponding input, not pretend it worked.
Legacy SDL button data uses action/button/pressed or action=left_stick/x/y.

## OCR discovery and evidence

Windows OCR uses local language models, not cloud credentials. It derives text
boxes, samples stability across frames and tries bounded candidate controls.
Known purchase/delete/exit/external-link labels are filtered heuristically;
this is not a universal safety classifier. Do not run against sensitive apps.
Missing OCR models are environment blockers. Icon-only UI and dynamic combat
need a different driver/oracle. Rotation detection does not prove input geometry.

Results include route.json, references, events.jsonl where relevant, graph/map,
JSON/HTML/JUnit, screenshots and logs. passed means the selected verified route,
not complete UI coverage. coverage_complete remains false for bounded discovery.
Exit codes: passed=0, needs_review=2, timeout=3, crashed=4, exited_early=5,
error=6, cancelled=130. A marker consumed by native code is not an input ACK.

Offline checks use a synthetic application. A real Windows TestApp test checks
only the described menu transition. Neither result accepts Android GPU, latency,
audio or physical controllers. Those require a separate device test.

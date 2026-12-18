# Adapter and runtime contracts

[Russian bridge notes](runtime-contract.ru.md).

Adapters expose capabilities explicitly: capture, pointer, multitouch,
keyboard, gamepad, snapshot and metrics. Unimplemented capabilities are false,
not successful stubs. Capture space is host-client, device-screen, raw guest
renderbuffer, fixture, or a driver-declared space. Matrices preserve that field.

## Stock desktop

The Windows adapter binds the visible window to the PID it launched, requires
foreground ownership, and sends pointer/key messages only to that window.
Geometry must match the scenario; no global mouse movement or guessed scaling.
An external mouse is not true multitouch. Focus/modal/capture restrictions must
block a run rather than drive another application. GUI work on Linux/macOS
currently needs an explicit JSON driver; installing the toolkit does not grant
screen-recording or accessibility permissions.

Explicit target allowBackground=true selects an owned-HWND capture/message
mode instead of screen-region capture. It does not activate or inspect other
apps. Some OpenGL drivers return black offscreen windows; this mode is
experimental and cannot be accepted from capture transport success alone.

## Android

ADB is downloaded from Google's official platform-tools metadata when needed.
The serial/package/launch intent are explicit. Preflight checks ready, awake,
unlocked and home-screen state. Foreground assertions surround captures/input.
Only a package actually launched by this run is stopped. No uninstall,
permission grants, APK replacement or private library import is automatic.
ADB shell input cannot guarantee simultaneous fingers or guest-frame timing.

## Generic JSON driver

A target declares adapter=json-driver, driver=[executable,arg,...] and
allowDriver=true. A command in a scenario or downloaded frame is never executed.
The local driver exchanges newline-delimited JSON over stdin/stdout:

```
{"operation":"hello","protocol":"emulator-test-driver-v1"}
{"ok":true,"capabilities":{"capture":true,"pointer":true},"captureSpace":"host-client"}
```

Next requests: launch(app,options), capture, pointer(phase,x,y,finger),
key(key), gamepad(data). Each replies ok=true or ok=false/error.
Capture returns pngBase64. Diagnostics go to stderr, not the protocol stream.
Requests have bounded response waits. Process ownership and cleanup stay local.
The bundled fixture-driver is a synthetic test, never a game compatibility result.

## Optional Charlotka diagnostic bridge

The separate native checkout implements src/window/diagnostic_input.rs and
the OpenGLES frame/pair capture modules. Debug or desktop-diagnostic-input
builds may provide these hooks; a stock touchHLE fork is not presumed to do so.
Per-run paths are passed only into the owned process:

```
SUPERDUPER_DIAGNOSTIC_POINTER_REQUEST=<run>/pointer.json
SUPERDUPER_DIAGNOSTIC_GAMEPAD_REQUEST=<run>/gamepad.json
SUPERDUPER_FRAME_CAPTURE_REQUEST=<run>/frame.request
SUPERDUPER_FRAME_CAPTURE_OUTPUT=<run>/frame.ppm
```

Pointer JSON: phase/down|move|up|tap|text|return|backspace, x, y, optional
space=host|uikit, finger 0..9. Consuming/removing a marker is not a successful
input ACK. Confirm visible effect and log errors. Do not infer guest coordinates
from an unverified raw framebuffer rotation.

For paired direct ES1 capture, marker `paired-es1 UNIQUE_ID` requests guest and
host of the same present. Output is frame.ID.guest.ppm, frame.ID.host.ppm,
frame.ID.json and optional state/error JSON. Manifest includes protocol
paired-es1-v1, frameId, route, dimensions, hashes, viewport and orientation.
`paired-frame.py` validates the pair and creates viewable PNGs. Unsupported ES2
or compositor paths may report error.json; they are not successful black frames.

# Validation and release scope

## Version 0.1 baseline (18 December 2026)

The first package passed 10 portable tests (one Windows symlink skip), 53
harness tests with an explicit project checkout, five performance-parser tests,
24 infrastructure checks including a real Windows TestApp route, phone-guard
mocks and owned-process cleanup checks. The counters overlap and must not be
summed. Relocated ZIP and GitHub clone integrity checks passed; Windows/Linux
CI run 50306840811 passed. This did not approve any commercial game or phone.

## Version 0.2 acceptance

Automatic setup must be tested with a new managed home and no existing venv.
Pinned runtime preparation must verify actual downloaded archives. Neutral
adapter tests require both a successful route and a negative visual control,
separate matrix sandboxes, missing-capability/geometry/input-release failures,
and cleanup tests. Installation/update must preserve an existing skill backup.

Local Windows acceptance passed with a new managed home: uv/Python/Pillow were
downloaded automatically, all offline suites passed, and the complete skill
was installed into an isolated Codex directory. A subsequent update preserved
the previous skill backup. Official platform-tools also downloaded/verified
without contacting a device. Native bridge capture/input verified START → DONE
in the bundled original ARM UIProbe application.

Eleven neutral-adapter tests passed, including a positive/negative visual oracle,
two-target matrix, independent prepared-map exploration/replay, capability and
geometry refusals, held-event rejection, isolated staging, and installer
idempotence/backup/unrelated-destination checks. These are tooling results.

Pinned Windows touchHLE 0.3.0 and Reborn 1.5.8 archives downloaded and their
executables answered --help. This does not constitute a game test. The external
Windows adapter was blocked by foreground restrictions in the current desktop
session; explicit owned-window offscreen capture returned black for this GL
driver and was not promoted to verified. Preserve this limitation rather than
claiming a successful visual fork comparison.

macOS/Linux desktop input, Android
physical acceptance, arbitrary native SDK installation and game completion are
outside the base setup claim. CI explicitly skips GUI-only panel tests.

# `just test-ui-properties` recipe

Add this recipe to the adopting project's justfile. Keep it out of `check` and `test`. The justfile needs `set positional-arguments` so extra recipe arguments reach the runner.

If `_wait-cpu` is missing, add the fragment from `setup-strict-checks` first. When `BUILD_SCRATCH_ROOT` is set, the recipe re-executes through `scripts/with-build-scratch` so `TMPDIR` is the private run directory. When scratch is unset, an empty `TMPDIR` becomes `/tmp`.

Set the three caps before the runner starts. An unset cap may take the example default. Fail when a cap is empty or not a positive integer. A project may lower a default. It may not leave a cap empty.

```just
# Bounded UI property exploration. Keep out of check and test.
[doc("Explore random valid UI actions and fail on invariant violations.")]
test-ui-properties *args: _wait-cpu
    #!/bin/sh
    set -eu
    if [ "${BUILD_SCRATCH_ROOT+x}" = x ]; then
        test -n "$BUILD_SCRATCH_ROOT" || { echo "BUILD_SCRATCH_ROOT is empty" >&2; exit 1; }
        if [ -z "${UI_PROPERTY_IN_SCRATCH:-}" ]; then
            test -x scripts/with-build-scratch || { echo "missing scripts/with-build-scratch" >&2; exit 1; }
            UI_PROPERTY_IN_SCRATCH=1
            export UI_PROPERTY_IN_SCRATCH
            exec scripts/with-build-scratch sh -c 'exec "$0" "$@"' "$0" "$@"
        fi
    fi
    : "${TMPDIR:=/tmp}"
    for name in UI_PROPERTY_MAX_STEPS UI_PROPERTY_MAX_RUNS UI_PROPERTY_TIMEOUT_SEC; do
        eval "isset=\${$name+set}"
        eval "value=\${$name-}"
        if [ "$isset" = set ] && [ -z "$value" ]; then
            echo "UI property caps must be positive integers" >&2
            exit 1
        fi
    done
    : "${UI_PROPERTY_MAX_STEPS:=50}"
    : "${UI_PROPERTY_MAX_RUNS:=20}"
    : "${UI_PROPERTY_TIMEOUT_SEC:=120}"
    for cap in "$UI_PROPERTY_MAX_STEPS" "$UI_PROPERTY_MAX_RUNS" "$UI_PROPERTY_TIMEOUT_SEC"; do
        case "$cap" in
            ''|*[!0-9]*|0|0*) echo "UI property caps must be positive integers" >&2; exit 1 ;;
        esac
    done
    out=${UI_PROPERTY_OUT:-$TMPDIR/ui-properties}
    mkdir -p "$out"
    export UI_PROPERTY_OUT="$out"
    export UI_PROPERTY_MAX_STEPS UI_PROPERTY_MAX_RUNS UI_PROPERTY_TIMEOUT_SEC
    command -v timeout >/dev/null || { echo "install timeout" >&2; exit 1; }
    # Replace the next two lines with probes for the stack this project uses.
    # A missing required tool must fail with an install message.
    echo "wire the project UI property stack probes" >&2
    exit 1
    # Keep ui_timeout and timeout --kill-after=5s. Replace only the placeholder runner.
    # The runner must stop at UI_PROPERTY_MAX_STEPS and UI_PROPERTY_MAX_RUNS.
    ui_timeout=$((UI_PROPERTY_TIMEOUT_SEC + 10))
    timeout --kill-after=5s "$ui_timeout" sh -c 'echo "wire the project UI property runner" >&2; exit 1' runner "$@"
```

The placeholder probes and the placeholder runner fail until the project wires real commands. That keeps a missing stack or runner from looking like a pass. Replace the probe placeholder with checks for the stack this project uses, such as `fast-check`, Playwright, Hypothesis, Bombadil, a PTY helper, a virtual terminal, the Qt offscreen plugin, an AT-SPI2 inspector, or `gui-sandbox`. A missing required tool fails with an install message.

The runner writes traces, screenshots, and seeds under `$UI_PROPERTY_OUT`. The wrapper duration is `UI_PROPERTY_TIMEOUT_SEC` plus 10 seconds, so runner startup can finish inside a healthy full-length run. `timeout --kill-after=5s` still fails a hang, including a runner that ignores SIGTERM. The runner itself must stop at the step cap, the run cap, and the time cap. Extra recipe arguments go to the runner through `"$@"`. Keep the recipe body in POSIX `sh`. Replay each committed sequence from `just test` under a timeout so a hang fails instead of stalling `just test`.

A TUI runner opens a real PTY, feeds random keys, mouse events, ANSI escapes, and SIGWINCH resizes, and reads the screen through a virtual terminal. Include 1x1 and 10x1 resizes: set the PTY window size, then deliver `SIGWINCH` to the child. Fail when the cursor or cells leave the grid. Fail when the model and the virtual screen disagree after a transition. After the child exits or crashes, fail unless the virtual terminal's final state has the alternate screen off, the cursor visible, and mouse reporting off, and the PTY termios flags match the cooked state saved before launch. The restore sequences are `\x1b[?1049l`, `\x1b[?25h`, `\x1b[?1000l`, `\x1b[?1002l`, `\x1b[?1003l`, and `\x1b[?1006l`. An earlier restore sequence in the byte stream is not proof of the final state. A Qt runner sets `QT_QPA_PLATFORM=offscreen` and `QT_ACCESSIBILITY=1`, or starts inside `gui-sandbox` when a compositor is required. On every random transition, inspect AT-SPI2 names, roles, and modal focus.

# `just test-ui-properties` recipe

Add this recipe to the adopting project's justfile. Keep it out of `check` and `test`. The justfile needs `set positional-arguments` so extra recipe arguments reach the runner.

If `_wait-cpu` is missing, add the fragment from `setup-strict-checks` first. When `BUILD_SCRATCH_ROOT` is set, the recipe re-executes through `scripts/with-build-scratch` so `TMPDIR` is the private run directory. When scratch is unset, an empty `TMPDIR` becomes `/tmp`.

Set the three caps before the runner starts. An unset cap may take the example default. An empty or non-positive cap fails the recipe. A project may lower a default. It may not leave a cap empty.

```just
# Bounded UI property exploration. Keep out of check and test.
[doc("Explore random valid UI actions and fail on invariant violations.")]
test-ui-properties *args: _wait-cpu
    #!/bin/sh
    set -eu
    if [ -n "${BUILD_SCRATCH_ROOT:-}" ] && [ -z "${UI_PROPERTY_IN_SCRATCH:-}" ]; then
        test -x scripts/with-build-scratch || { echo "missing scripts/with-build-scratch" >&2; exit 1; }
        UI_PROPERTY_IN_SCRATCH=1
        export UI_PROPERTY_IN_SCRATCH
        exec scripts/with-build-scratch sh -c 'exec "$0" "$@"' "$0" "$@"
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
            ''|*[!0-9]*|0) echo "UI property caps must be positive integers" >&2; exit 1 ;;
        esac
    done
    out=${UI_PROPERTY_OUT:-$TMPDIR/ui-properties}
    mkdir -p "$out"
    export UI_PROPERTY_OUT="$out"
    export UI_PROPERTY_MAX_STEPS UI_PROPERTY_MAX_RUNS UI_PROPERTY_TIMEOUT_SEC
    command -v timeout >/dev/null || { echo "install timeout" >&2; exit 1; }
    # Replace the next line with the project's bounded runner.
    # The runner must stop at UI_PROPERTY_MAX_STEPS and UI_PROPERTY_MAX_RUNS.
    timeout "$UI_PROPERTY_TIMEOUT_SEC" sh -c 'echo "wire the project UI property runner" >&2; exit 1' runner "$@"
```

The placeholder runner fails until the project wires a real command. That keeps a missing runner from looking like a pass.

The runner writes traces, screenshots, and seeds under `$UI_PROPERTY_OUT`. `timeout` enforces the time cap even when the UI hangs. The runner itself must stop at the step cap and the run cap. Extra recipe arguments go to the runner through `"$@"`. Keep the recipe body in POSIX `sh`.

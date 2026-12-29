"""Shell helpers written into a new sidecar."""

from __future__ import annotations

WITH_BUILD_SCRATCH_TEMPLATE = """#!/bin/sh
# Hold the run directory lock while the command and its children use TMPDIR.
set -eu

if [ "${{BUILD_SCRATCH_ROOT+x}}" != x ]; then
\texec "$@"
fi
if [ -z "$BUILD_SCRATCH_ROOT" ]; then
\tprintf '%s\\n' 'build scratch: BUILD_SCRATCH_ROOT is not an accessible directory: <empty>' >&2
\texit 1
fi

case $BUILD_SCRATCH_ROOT in
/* | ./* | ../*) scratch_root_input=$BUILD_SCRATCH_ROOT ;;
*) scratch_root_input=./$BUILD_SCRATCH_ROOT ;;
esac
if scratch_root=$(
\tCDPATH=''
\texport CDPATH
\tcd "$scratch_root_input" 2>/dev/null && pwd -P
); then
\t:
else
\tprintf 'build scratch: BUILD_SCRATCH_ROOT is not an accessible directory: %s\\n' "$BUILD_SCRATCH_ROOT" >&2
\texit 1
fi
if /usr/bin/env flock --version >/dev/null 2>&1; then
\t:
else
\tprintf 'build scratch: flock is required when BUILD_SCRATCH_ROOT is set\\n' >&2
\texit 1
fi
project={project}
if run_dir=$(mktemp -d "$scratch_root/$project.XXXXXXXX"); then
\t:
else
\tprintf 'build scratch: cannot create a private run directory under %s\\n' "$scratch_root" >&2
\texit 1
fi

export TMPDIR="$run_dir"
# shellcheck disable=SC2016
exec /usr/bin/env flock --exclusive "$run_dir" sh -ec '
\tproject=$1
\tshift
\tprintf "%s\\n" "$project" > "$TMPDIR/.build-scratch-project"
\towner=
\tif [ -n "${{AGENT_OPS_DISPATCH_ID-}}" ]; then owner=dispatch:$AGENT_OPS_DISPATCH_ID
\telif [ -n "${{HERDR_PANE_ID-}}" ]; then owner=pane:$HERDR_PANE_ID
\telif [ -n "${{CLAUDE_SESSION_ID-}}" ]; then owner=session:$CLAUDE_SESSION_ID
\tfi
\tif [ -n "$owner" ]; then
\t\towner_id=${{owner#*:}}
\t\tcase $owner_id in
\t\t*[!A-Za-z0-9._:-]*) owner_ok=no ;;
\t\t*) if [ "${{#owner_id}}" -le 128 ]; then owner_ok=yes; else owner_ok=no; fi ;;
\t\tesac
\t\tif [ "$owner_ok" = yes ]; then
\t\t\tprintf "%s\\n" "$owner" > "$TMPDIR/.build-scratch-owner"
\t\telse
\t\t\tprintf "build scratch: not recording invalid owner id\\n" >&2
\t\tfi
\tfi
\texec "$@"
' sh "$project" "$@"
"""
CLEAN_BUILD_SCRATCH_SCRIPT = """#!/bin/sh
# Reclaim this project's marked runs without waiting on active builds.
set -eu

if [ "$#" -ne 1 ] || [ -z "$1" ]; then
\tprintf '%s\\n' 'usage: clean-build-scratch PROJECT_PREFIX' >&2
\texit 2
fi
prefix=$1
case $prefix in
*/*)
\tprintf '%s\\n' 'build scratch: project name must be a single path component' >&2
\texit 2
\t;;
esac
if [ "${BUILD_SCRATCH_ROOT+x}" != x ]; then
\texit 0
fi
if [ -z "$BUILD_SCRATCH_ROOT" ]; then
\tprintf '%s\\n' 'build scratch: BUILD_SCRATCH_ROOT is not an accessible directory: <empty>' >&2
\texit 1
fi
case $BUILD_SCRATCH_ROOT in
/* | ./* | ../*) root_input=$BUILD_SCRATCH_ROOT ;;
*) root_input=./$BUILD_SCRATCH_ROOT ;;
esac
if root=$(
\tCDPATH=''
\texport CDPATH
\tcd "$root_input" 2>/dev/null && pwd -P
); then
\t:
else
\tprintf 'build scratch: BUILD_SCRATCH_ROOT is not an accessible directory: %s\\n' "$BUILD_SCRATCH_ROOT" >&2
\texit 1
fi

same_open_file() {
\topen_fd=$1
\topen_path=$2
\tif /usr/bin/env test "/dev/fd/$open_fd" -ef "$open_path"; then
\t\treturn 0
\tfi
\tcommand -v python3 >/dev/null 2>&1 || return 1
\tpython3 -c 'import os, sys
fd, path = int(sys.argv[1]), sys.argv[2]
try:
    opened, named = os.fstat(fd), os.stat(path)
except OSError:
    raise SystemExit(1)
raise SystemExit(0 if (opened.st_dev, opened.st_ino) == (named.st_dev, named.st_ino) else 1)' "$open_fd" "$open_path" || return $?
}

cleanup_locked_run() {
\tcleanup_started=true
\tlocked_run=$1
\tlocked_marker=$2
\tif /usr/bin/env flock --exclusive --nonblock --conflict-exit-code 75 9; then
\t\tif [ ! -L "$locked_run" ] && /usr/bin/env test -O "$locked_run" &&
\t\t\tsame_open_file 9 "$locked_run" &&
\t\t\t[ ! -L "$locked_marker" ] && [ -f "$locked_marker" ]; then
\t\t\tif printf '%s\\n' "$prefix" | cmp -s - "$locked_marker"; then
\t\t\t\t:
\t\t\telse
\t\t\t\tstatus=$?
\t\t\t\t[ "$status" -eq 1 ] && return 0
\t\t\t\tprintf 'build scratch: cannot compare marker: %s\\n' "$locked_marker" >&2
\t\t\t\treturn "$status"
\t\t\tfi
\t\t\t/usr/bin/env rm -rf --one-file-system -- "$locked_run" || return "$?"
\t\tfi
\telse
\t\tstatus=$?
\t\t[ "$status" -eq 75 ] || return "$status"
\tfi
}

for run in "$root"/"$prefix".*; do
\tmarker="$run/.build-scratch-project"
\t[ ! -L "$run" ] && [ -d "$run" ] && /usr/bin/env test -O "$run" &&
\t\t[ ! -L "$marker" ] && [ -f "$marker" ] || continue
\tcleanup_started=false
\t# shellcheck disable=SC2094
\tif cleanup_locked_run "$run" "$marker" 9<"$run"; then
\t\t:
\telse
\t\tstatus=$?
\t\tif [ "$cleanup_started" = false ]; then
\t\t\t[ ! -e "$run" ] && continue
\t\t\tprintf 'build scratch: cannot open %s\\n' "$run" >&2
\t\t\texit 1
\t\tfi
\t\texit "$status"
\tfi
done
"""

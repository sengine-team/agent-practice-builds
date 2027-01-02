---
name: strict-qml-checks
description: Use when configuring or auditing QML, Qt Quick, or Quickshell checks with Qt 6 qmllint (.qmllint.ini, import paths, host-type stubs) and justfile recipes. Not for routine QML edits under an existing gate.
---

# Strict QML checks

Run Qt 6 `qmllint` over every tracked QML file and fail on any warning. Load `setup-strict-checks` first for the shared justfile conventions.

## Tools and versions

Use `qmllint` from Qt 6.8 or later. Qt 6.8 added `--max-warnings` (`-W`). Since 6.8, qmllint exits 0 when it finds only warnings. With `--max-warnings 0` it exits non-zero on the first warning. Qt 6.7 and earlier fail on any warning by default and reject `--max-warnings` as an unknown option.

Severity levels decide what counts:

- `error` always fails.
- `warning` fails once the count passes `--max-warnings`.
- `info` is printed but never fails. `unused-imports` is `info` by default.
- `disable` turns the check off.

qmllint is often not on `PATH`. Arch and Debian put it in `/usr/lib/qt6/bin`. Fedora and openSUSE put it in `/usr/lib64/qt6/bin`, with `qmllint-qt6` or `qmllint6` on `PATH`. The recipe below tries those names and directories and accepts a `QMLLINT` override. A Qt 5 `qmllint` earlier on `PATH` fails with an unknown-option error; set `QMLLINT` to the Qt 6 binary.

Qt comes from the system or the Qt installer, so mise cannot pin it. Record the Qt version the project needs in its README or CI image.

## Configuration

### Import paths and stubs

qmllint must resolve every module a file imports, or it reports `import` and `unresolved-type` warnings.

- Pass `-I <dir>` for each local QML module directory, such as `-I plugin` or `-I src/qml`.
- Quickshell (`qs.*`) types and C++ singletons exist only inside the running host. Write small stub QML modules for them, for example under `tests/qml/stubs`, and pass `-I tests/qml/stubs`. The same stubs let offscreen `qmltestrunner` load the components without a compositor.

### `.qmllint.ini`

qmllint reads `.qmllint.ini` from the linted file's directory and its parents, so one file at the repository root covers the tree. `qmllint --write-defaults` writes the full default file. Keep only the lines you change.

Keys in the `[Warnings]` section are CamelCase names. They differ from the command-line category names in `qmllint --help`:

| Command-line option | `.qmllint.ini` key |
| --- | --- |
| `--unqualified` | `UnqualifiedAccess` |
| `--missing-property` | `MissingProperty` |
| `--missing-type` | `MissingType` |
| `--unresolved-type` | `UnresolvedType` |
| `--import` | `ImportFailure` |
| `--unused-imports` | `UnusedImports` |

A minimal strict file:

```ini
[General]
MaxWarnings=0

[Warnings]
UnqualifiedAccess=error
MissingProperty=error
MissingType=error
UnresolvedType=error
UnusedImports=warning
```

`MaxWarnings=0` makes a plain `qmllint` run fail on warnings too, so an editor or a manual run agrees with the gate. Raising `UnusedImports` from `info` to `warning` makes stale imports fail. Never set `Syntax`, `MissingProperty`, `MissingType`, or `ImportFailure` to `disable`.

## Existing repositories

1. Run `just qmllint --max-warnings 0 -I <import-dir> <files>` once and count warnings per category.
2. Add stubs and `-I` paths first. Most `import` and `unresolved-type` warnings are missing paths, not code defects.
3. Fix unqualified access by qualifying with the owner's `id`, such as `root.count`. Fix missing required properties and signal handler parameters in the code rather than lowering their severity.
4. For a large legacy tree, narrow the file list with a pathspec, such as `git ls-files -- 'src/*.qml' ':!:src/legacy/'`, and widen it as directories are cleaned.

## justfile recipes

`lint-qml` lists tracked QML files and fails when there are none. It passes them to the `qmllint` recipe, which finds the binary in one place. Replace `-I plugin` with the project's import and stub directories.

```just
# Lint tracked QML files. Any warning fails.
lint-qml:
    #!/bin/sh
    set -euf
    IFS='
    '
    set -- $(git -c core.quotepath=off ls-files -- '*.qml')
    [ "$#" -gt 0 ] || { echo "lint-qml: no tracked .qml files" >&2; exit 1; }
    "{{just_executable()}}" --justfile "{{justfile()}}" qmllint --max-warnings 0 -I plugin "$@"

# Run Qt 6 qmllint with any arguments.
qmllint *args:
    #!/bin/sh
    set -eu
    q=${QMLLINT:-}
    if [ -z "$q" ]; then
        for c in qmllint6 qmllint-qt6 qmllint /usr/lib/qt6/bin/qmllint /usr/lib64/qt6/bin/qmllint; do
            if command -v "$c" >/dev/null 2>&1; then q=$c; break; fi
        done
    fi
    command -v "$q" >/dev/null 2>&1 || { echo "install Qt 6.8 or later qmllint, or set QMLLINT" >&2; exit 1; }
    exec "$q" "$@"
```

A QML-only repository may name `lint-qml` plain `lint`. The router shows how to compose suffixed recipes into `check` and `ci`.

Pair `lint-qml` with offscreen `qmltestrunner` in `test`. The [QML recipe example](../agent-practice-builds/references/recipes.md#qml-projects-with-qt-6-qmllint-and-qmltestrunner) shows the `QT_QPA_PLATFORM=offscreen` invocation.

## Verify the gate fails

1. Run `just lint-qml` and confirm it exits 0.
2. In a child item, read a parent property without its `id`, such as `width: count`. Confirm `just lint-qml` reports `Unqualified access [unqualified]` and exits non-zero, then revert.
3. Rename a property to one that does not exist and confirm `just lint-qml` fails, then revert.
4. Run `QMLLINT=/nonexistent just lint-qml` and confirm it prints the install message and fails.
5. Run the full gate and confirm it exits 0.

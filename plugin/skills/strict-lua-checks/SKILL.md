---
name: strict-lua-checks
description: Use when checking Lua files (.lua, .luacheckrc, .luarc.json, stylua.toml) with luac or luajit syntax checks, luacheck or selene, stylua, or lua-language-server --check, including globals for embedded hosts such as Neovim, Hyprland, or Yazi.
---

# Strict Lua checks

Parse, lint, format-check, and typecheck every tracked Lua file. Load `setup-strict-checks` first for the shared justfile conventions.

## Tools and versions

| Check | Tool | What it catches |
| --- | --- | --- |
| Syntax | `luac -p`, or `luajit -b <file> /dev/null` on LuaJIT | Parse errors, with no extra install |
| Lint | `luacheck` (the recipes use luacheck; swap in `selene` if the project already uses it) | Undefined globals, unused variables, shadowing |
| Format | `stylua --check` | Formatting drift |
| Types | `lua-language-server --check` | Type mismatches, possible nil access, wrong argument types |

Notes on versions:

- **luac** checks against its own Lua version. On a machine whose `luac` is newer than the target, point `LUAC` at the matching compiler, such as `LUAC=luac5.4`.
- **LuaJIT** has no `luac`. `luajit -b <file> /dev/null` compiles to nowhere and exits 1 on a syntax error. `luajit -bl` also works but prints a bytecode listing.
- **luacheck** added `std = "lua54"` in 0.25.0. Use the maintained `lunarmodules/luacheck` releases, 1.x today.
- **lua-language-server** (LuaLS) needs 3.13.6 or later. Earlier versions exit 0 from `--check` even when they find problems. Run the disposable type error in the last section to confirm.

Pin stylua and luacheck in `mise.toml` as the router shows. Install LuaLS from its GitHub release or the system package, and record the version.

### How `lua-language-server --check` behaves

- It checks the directory given to `--check`, not a file list. It skips paths in `.gitignore` and `workspace.ignoreDir`. It does check untracked files that are not ignored.
- In check mode it opens every file, so diagnostics that need an open file, such as `need-check-nil` and `param-type-mismatch`, run too.
- `--checklevel=Warning` reports diagnostics of severity Warning or Error. Lower ones are dropped, so raise any Hint you care about, such as `unused-local`, to Warning in `.luarc.json`.
- A misspelled level such as `--checklevel=warning` prints an error and exits 0. Copy the flag exactly.
- By default it writes logs and generated library files under its install directory. The recipe passes `--logpath` and `--metapath` to a temporary directory it removes afterwards.

## Configuration

Embedded Lua runs inside a host that provides globals: Neovim `vim`, Hyprland `hl`, Yazi `ya`, `cx`, `ps`, and `ui`. Declare the host's globals instead of turning off undefined-global checks, so real typos still fail.

### `.luacheckrc`

```lua
std = "lua54" -- or "luajit" / "lua53"
unused_args = true
max_line_length = false

-- Read-only globals provided by the embedding host.
read_globals = {
    -- "vim",
    -- "hl",
    -- "ya", "cx", "ps", "ui",
}
```

### `stylua.toml`

```toml
syntax = "Lua54"
column_width = 120
indent_type = "Spaces"
indent_width = 2
quote_style = "AutoPreferDouble"
```

### `.luarc.json`

```json
{
  "$schema": "https://raw.githubusercontent.com/LuaLS/vscode-lua/master/setting/schema.json",
  "runtime.version": "Lua 5.4",
  "diagnostics.globals": [],
  "diagnostics.severity": {
    "undefined-global": "Error",
    "unused-local": "Warning",
    "param-type-mismatch": "Error",
    "return-type-mismatch": "Error",
    "assign-type-mismatch": "Error"
  },
  "workspace.checkThirdParty": false
}
```

Add the host's globals to `diagnostics.globals`. For host API types, add a LuaCATS stub file (`---@meta`, `---@class`, `---@param`) to the repository or to `workspace.library`. Put vendored directories in `workspace.ignoreDir`.

## Existing repositories

1. Run each recipe once and count findings per tool.
2. Declare the host's real globals first. Most first-run lint errors in embedded Lua are host globals.
3. Apply `just format-lua` in its own commit, apart from behavior changes.
4. Add LuaCATS annotations module by module. LuaLS finds more type errors as annotations grow, so expect new findings and fix them as they appear.
5. Leave vendored Lua out with a pathspec, such as `git ls-files -- '*.lua' ':!:vendor/'`, and with `workspace.ignoreDir` for LuaLS.

## justfile recipes

Each recipe lists tracked Lua files with `git ls-files`, fails when there are none, and fails with an install message when its tool is missing. The `IFS` and `set -f` lines split the list on newlines only, so paths with spaces stay intact.

```just
# Parse every tracked Lua file with the target version's compiler.
syntax-lua:
    #!/bin/sh
    set -euf
    luac=${LUAC:-luac}
    command -v "$luac" >/dev/null || { echo "install $luac for the target Lua version, or set LUAC" >&2; exit 1; }
    IFS='
    '
    set -- $(git -c core.quotepath=off ls-files -- '*.lua')
    [ "$#" -gt 0 ] || { echo "syntax-lua: no tracked .lua files" >&2; exit 1; }
    "$luac" -p "$@"

# Lint tracked Lua files.
lint-lua: syntax-lua
    #!/bin/sh
    set -euf
    command -v luacheck >/dev/null || { echo "install luacheck" >&2; exit 1; }
    IFS='
    '
    set -- $(git -c core.quotepath=off ls-files -- '*.lua')
    [ "$#" -gt 0 ] || { echo "lint-lua: no tracked .lua files" >&2; exit 1; }
    luacheck "$@"

# Check formatting of tracked Lua files without writing.
format-check-lua:
    #!/bin/sh
    set -euf
    command -v stylua >/dev/null || { echo "install stylua" >&2; exit 1; }
    IFS='
    '
    set -- $(git -c core.quotepath=off ls-files -- '*.lua')
    [ "$#" -gt 0 ] || { echo "format-check-lua: no tracked .lua files" >&2; exit 1; }
    stylua --check "$@"

# Rewrite tracked Lua files in place.
format-lua:
    #!/bin/sh
    set -euf
    IFS='
    '
    set -- $(git -c core.quotepath=off ls-files -- '*.lua')
    [ "$#" -gt 0 ] || { echo "format-lua: no tracked .lua files" >&2; exit 1; }
    stylua "$@"

# Typecheck the repository with lua-language-server.
typecheck-lua:
    #!/bin/sh
    set -eu
    command -v lua-language-server >/dev/null || { echo "install lua-language-server 3.13.6 or later" >&2; exit 1; }
    git -c core.quotepath=off ls-files -- '*.lua' | grep -q . || { echo "typecheck-lua: no tracked .lua files" >&2; exit 1; }
    logs=$(mktemp -d)
    trap 'rm -rf "$logs"' EXIT
    lua-language-server --check=. --checklevel=Warning --logpath="$logs" --metapath="$logs/meta"
```

On LuaJIT, replace the last line of `syntax-lua` with `for f in "$@"; do luajit -b "$f" /dev/null; done` and check for `luajit` instead of `luac`.

A Lua-only repository may compose these into bare `lint`, `format-check`, and `typecheck`, with `syntax-lua` under `lint`. The router shows how to compose suffixed recipes into `check` and `ci`. A single helper script in a mixed repository needs at least `syntax-lua` and `lint-lua`.

## Verify the gate fails

1. Run `just syntax-lua lint-lua format-check-lua typecheck-lua` and confirm it exits 0.
2. Delete the last `end` in a file. Confirm `just syntax-lua` fails, then revert.
3. Use an undefined global such as `print(undefinedthing)`. Confirm `just lint-lua` fails, then revert.
4. Add a type error that luacheck cannot see. Annotate a function with `---@param n integer` and call it with a string, `m.double("two")`. Confirm `just typecheck-lua` reports `param-type-mismatch` and exits non-zero, then revert. If it exits 0 while printing the problem, LuaLS is older than 3.13.6.
5. Run `just lint-lua` with luacheck removed from `PATH` and confirm it prints `install luacheck` and fails.
6. Run the full gate and confirm it exits 0.

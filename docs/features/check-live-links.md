---
kind: feature
status: draft
last_verified: 2026-12-13
actors: [human, llm]
surfaces: [cli]
source_paths:
  - scripts/check-live-links
  - scripts/check_live_links.py
  - scripts/practice_builds/live_links/**
---

# Find runtime paths that point into Git worktrees

`check-live-links` finds installed paths that can load code directly from a Git worktree. Run it after an isolated install to check that the runtime uses copies.

## Agent Index

- **Kind:** feature
- **Status:** draft
- **Read when:** Checking a scratch install or auditing runtime links in the current home.

## Sub-features

- `feat.check-live-links` (`human` / `cli`) Report runtime paths that resolve into Git worktrees.

## How to get to it

Use the installed command or run `scripts/check-live-links` from this checkout.

## Driving it

### Scan a scratch home or the current home

```sh
check-live-links home "$scratch_home" --repo "$repo"
check-live-links home "$HOME"
```

`--repo` restricts findings to targets inside that directory. The scanner looks for symlinks under `.config/omarchy/plugins`, `.config/systemd/user`, `.local/bin`, `.claude/skills`, and `.agents/skills` relative to the selected home. It also checks absolute `ExecStart` paths in top-level user service files and editable uv tools. When the selected home resolves to `$HOME`, it adds absolute `PATH` entries and same-user `quickshell` or `qs` process paths from `-p` and `--path`.

It prints each finding as `runtime path -> resolved target (kind)`. Exit 0 means no findings, exit 1 means it found at least one, and exit 2 means a usage or input error. The scanner reads state and leaves repairs to the installer. Review `pip install -e`, `npm link`, tool-specific hook directories and user units outside the scanned directory manually.

## Gotchas

### Allow a specific runtime path

The current home can use `$XDG_CONFIG_HOME/agent-practice/live-links-allow.toml`. The default config root is `$HOME/.config`. Use `--allow-file <path>` to select an explicit file. Each entry uses the exact absolute runtime path printed on the left and a nonempty reason. Reading an allow file requires Python 3.11 or newer.

```toml
["/home/example/.local/bin/example"]
reason = "Approved exception for the rollout"
```

For an isolated install, scan the scratch directory from outside its HOME environment so the scanner omits the current-home checks and default allow file.

### Scratch proof

The fixture checks a symlink into a worktree, then replaces it with a copy and checks again.

```sh verify feat.check-live-links
checker="$REPO_ROOT/scripts/check-live-links"
target="$SCRATCH_DIR/product"
scratch_home="$SCRATCH_DIR/home"
git init -q --initial-branch=master "$target"
mkdir -p "$scratch_home/.local/bin"
printf '#!/bin/sh\nexit 0\n' > "$target/example"
ln -s "$target/example" "$scratch_home/.local/bin/example"
code=0
"$checker" home "$scratch_home" --repo "$target" > report || code=$?
test "$code" -eq 1
test "$(cat report)" = "$scratch_home/.local/bin/example -> $target/example (symlink)"
rm "$scratch_home/.local/bin/example"
cp "$target/example" "$scratch_home/.local/bin/example"
"$checker" home "$scratch_home" --repo "$target" > report
test ! -s report
```

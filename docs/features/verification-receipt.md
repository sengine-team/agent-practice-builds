---
kind: feature
status: draft
last_verified: 2026-12-13
actors: [human, llm]
surfaces: [cli]
source_paths:
  - scripts/verification-receipt
  - scripts/verification_receipt.py
  - scripts/practice_builds/receipts/**
---

# Record and verify installation receipts

`verification-receipt` records commands and artifacts against a clean Git commit. Use it to check isolated install evidence before [installing live](live-install-verification.md).

## Agent Index

- **Kind:** feature
- **Status:** draft
- **Read when:** Recording install evidence, checking receipt coverage, or detecting built-in live paths.

## Sub-features

- `feat.verification-receipt` (`human` / `cli`) Record, verify and discover live installation surfaces.

## How to get to it

Run the installed command or use `scripts/verification-receipt` from this checkout. Run `record` inside the product repository at the commit you want to test.

## Driving it

### Record an install and its evidence

1. Start the receipt with `--stage`, `--surface`, `--install-kind` and `--step`. Put the command after `--`. Use the filename stem of the feature doc as the surface.
2. For `omarchy-plugin`, also pass `--runtime-source` and `--runtime-copy`. The receipt records the source checkout, its commit and dirty state, and the copy's resolved path.
3. Append more steps with `--append <receipt>` and `--step <name>`. Use `--capture-stdout` to save standard output and repeat `--artifact <path>` to copy files. Place these options before `--`.

The stages are `sandbox-install`, `live-install`, and `live-capture`. The recorder prints the receipt path to standard error. It stores the JSON at `<state>/agent-practice/receipts/<repo>/<sha>/<stage>--<surface>.json`. The sibling directory with the same stem holds artifacts. The state directory is `XDG_STATE_HOME` or `~/.local/state`. Linked worktrees share the repository name.

The recorder saves command exit status and hashes the captured artifacts. A failed command normally writes a receipt and returns its status. Start a fresh receipt to retry a failed run. Starting over at the same repo, commit, stage and surface replaces the previous evidence. Appending requires the same clean commit and repository. If the command moves HEAD or dirties the tree, the recorder skips writing the updated receipt.

### Check a change for isolated install evidence

Run `verification-receipt verify --repo . --sha HEAD --base <base>`. The verifier reads feature docs at the requested commit and checks the Git diff from the base. Each feature doc with an `install_kind` and a list of `source_paths` globs describes a surface. A change matching those globs requires its `sandbox-install` receipt.

The built-in paths are `install.sh`, `systemd/user/*.service`, and `systemd/user/*.timer`. When the commit contains `plugin/manifest.json`, they also include `plugin/**`. A changed built-in path outside every declared surface produces `uncovered: <path>`. Add or extend the feature doc for that surface.

The verifier checks the `verification-receipt/v1` schema, receipt identity, step exits, and artifact presence, size and hashes. Follow the [isolated install flow](live-install-verification.md) to collect the evidence below.

| `install_kind` | Evidence beyond `install` and `link-check` |
| --- | --- |
| `omarchy-plugin` | `launch` with the copied shell, `validate` with `omarchy plugin validate`, and a screenshot |
| `host-config` | A screenshot |
| `systemd-user` | `unit-start` with captured `Result=success` for each enabled unit |
| `cli` | `smoke` running the installed command |

The verifier checks every recorded `unit-start` step for `Result=success`. The recipe operator checks that the receipt includes every enabled unit.

The verifier accepts a passing ancestor receipt when neither the surface paths nor the built-in paths changed between the two commits. It reports each passing receipt. Exit 0 means every required receipt passed, or the change required none. Exit 1 means evidence is missing or failed, or coverage is incomplete. Exit 2 means a usage or input error.

Run `verification-receipt surfaces --repo .` to list the built-in paths tracked at HEAD. It exits 1 when it finds any, 0 when it finds none, and 2 on error.

## Gotchas

Keep live receipts to support reports about the installed runtime. This scratch fixture proves that a failed command leaves a receipt and that a changed built-in path needs coverage.

```sh verify feat.verification-receipt
receipt="$REPO_ROOT/scripts/verification-receipt"
export XDG_STATE_HOME="$SCRATCH_DIR/state"
git init -q --initial-branch=master "$SCRATCH_DIR/product"
cd "$SCRATCH_DIR/product"
git -c user.name=Fixture -c user.email=fixture@example.invalid commit -q --allow-empty -m base
printf '#!/bin/sh\nexit 0\n' > install.sh
git add install.sh
git -c user.name=Fixture -c user.email=fixture@example.invalid commit -qm install
code=0
"$receipt" surfaces --repo . > "$SCRATCH_DIR/surfaces" || code=$?
test "$code" -eq 1
test "$(cat "$SCRATCH_DIR/surfaces")" = install.sh
code=0
"$receipt" verify --repo . --sha HEAD --base HEAD^ > "$SCRATCH_DIR/verify" || code=$?
test "$code" -eq 1
test "$(cat "$SCRATCH_DIR/verify")" = "uncovered: install.sh"
code=0
"$receipt" record --stage live-capture --surface fixture --install-kind cli \
    --step smoke -- sh -c 'exit 7' || code=$?
test "$code" -eq 7
test -s "$XDG_STATE_HOME/agent-practice/receipts/product/$(git rev-parse HEAD)/live-capture--fixture.json"
```

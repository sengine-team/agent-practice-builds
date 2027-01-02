---
name: strict-config-checks
description: Use when configuring or auditing checks for justfiles, GitHub Actions workflows, Markdown, YAML, TOML, or Dockerfiles with just --fmt, actionlint, zizmor, markdownlint-cli2, yamllint, taplo, or hadolint. Not for routine code edits under an existing gate.
---

# Strict config checks

Most repositories carry config and prose files next to their code. Check them in the same gate. Load `setup-strict-checks` first for the shared justfile conventions.

## Tools and versions

| Files | Tool | Check command |
| --- | --- | --- |
| `justfile`, `*.just` | just 1.50 or later | `just --unstable --fmt --check --justfile <file>` |
| `.github/workflows/*.yml` | actionlint | `actionlint <files>` |
| `.github/workflows/*.yml` | zizmor (security) | `zizmor <files>` |
| `*.md` | markdownlint-cli2 | `markdownlint-cli2 <files>` |
| `*.yml`, `*.yaml` | yamllint | `yamllint --strict <files>` |
| `*.toml` | taplo | `taplo fmt --check <files>`, `taplo lint <files>` |
| `Dockerfile` | hadolint | `hadolint <files>` |

Add a tool only when the repository has matching files. Use hadolint only in repositories that ship containers.

`just --fmt` became stable in just 1.50. Older versions need `--unstable`, and newer versions still accept it, so keep the flag. On just 1.49, `--fmt --check` without it fails with "The `--fmt` command is currently unstable".

These are standalone binaries. Pin exact versions in `mise.toml`, as the router's tool pinning section shows. markdownlint-cli2 is an npm package; in a Node repository add it with `npm install --save-dev --save-exact` instead.

zizmor runs its online audits only when it has a GitHub token (`GH_TOKEN` or `GITHUB_TOKEN`). Pass `--offline` for a run that must not use the network.

## Configuration

- yamllint: add `.yamllint.yaml`. GitHub workflows use `on:` as a key, which the default `truthy` rule reports, so turn off key checks:

  ```yaml
  ---
  extends: default
  rules:
    truthy:
      check-keys: false
  ```

- markdownlint-cli2: add `.markdownlint-cli2.yaml` only to turn off a rule the project's style contradicts, such as `MD013` line length. Name each disabled rule.
- taplo: add `.taplo.toml` only when the project already has a TOML style. taplo uses online schema catalogs only with `--default-schema-catalogs`, so the default run is offline.
- zizmor: fix findings rather than suppressing them. A suppression goes in `zizmor.yml` or an inline `# zizmor: ignore[<audit>]` comment with a reason.
- hadolint: put rule exceptions in `.hadolint.yaml` with a reason for each.

## Existing repositories

1. Run each check command once and count findings per tool before changing anything.
2. Fix formatting in its own commit: `just --unstable --fmt`, `taplo fmt`, `markdownlint-cli2 --fix`.
3. zizmor often reports unpinned actions and broad `permissions`. Pin actions to a commit hash and set `permissions: {}` at the top of each workflow, then grant each job what it needs.
4. For a large Markdown backlog, follow the router's baseline and ratchet section instead of disabling rules.

## justfile recipes

Each recipe lists tracked files with `git ls-files`. A recipe with no matching files prints a line and exits 0, because the repository has nothing to check. A recipe with matching files and no tool fails with an install message. A missing tool never counts as a skip.

The `IFS` and `set -f` lines split the file list on newlines only, so paths with spaces stay intact.

```just
# Check justfile and TOML formatting.
format-check-config: format-check-just-config format-check-toml-config

# Lint workflows, Markdown, YAML, TOML and Dockerfiles.
lint-config: lint-actions-config lint-md-config lint-yaml-config lint-toml-config lint-docker-config

format-check-just-config:
    #!/bin/sh
    set -euf
    IFS='
    '
    set -- $(git -c core.quotepath=off ls-files -- '*justfile' '*Justfile' '*.just')
    [ "$#" -gt 0 ] || { echo "no justfiles; skipping"; exit 0; }
    for f in "$@"; do just --unstable --fmt --check --justfile "$f"; done

format-check-toml-config:
    #!/bin/sh
    set -euf
    IFS='
    '
    set -- $(git -c core.quotepath=off ls-files -- '*.toml')
    [ "$#" -gt 0 ] || { echo "no TOML files; skipping"; exit 0; }
    command -v taplo >/dev/null || { echo "install taplo" >&2; exit 1; }
    taplo fmt --check "$@"

lint-toml-config:
    #!/bin/sh
    set -euf
    IFS='
    '
    set -- $(git -c core.quotepath=off ls-files -- '*.toml')
    [ "$#" -gt 0 ] || { echo "no TOML files; skipping"; exit 0; }
    command -v taplo >/dev/null || { echo "install taplo" >&2; exit 1; }
    taplo lint "$@"

lint-actions-config:
    #!/bin/sh
    set -euf
    IFS='
    '
    set -- $(git -c core.quotepath=off ls-files -- '.github/workflows/*.yml' '.github/workflows/*.yaml')
    [ "$#" -gt 0 ] || { echo "no workflows; skipping"; exit 0; }
    for t in actionlint zizmor; do
        command -v "$t" >/dev/null || { echo "install $t" >&2; exit 1; }
    done
    actionlint "$@"
    zizmor "$@"

lint-md-config:
    #!/bin/sh
    set -euf
    IFS='
    '
    set -- $(git -c core.quotepath=off ls-files -- '*.md')
    [ "$#" -gt 0 ] || { echo "no Markdown files; skipping"; exit 0; }
    command -v markdownlint-cli2 >/dev/null || { echo "install markdownlint-cli2" >&2; exit 1; }
    markdownlint-cli2 "$@"

lint-yaml-config:
    #!/bin/sh
    set -euf
    IFS='
    '
    set -- $(git -c core.quotepath=off ls-files -- '*.yml' '*.yaml')
    [ "$#" -gt 0 ] || { echo "no YAML files; skipping"; exit 0; }
    command -v yamllint >/dev/null || { echo "install yamllint" >&2; exit 1; }
    yamllint --strict "$@"

lint-docker-config:
    #!/bin/sh
    set -euf
    IFS='
    '
    set -- $(git -c core.quotepath=off ls-files -- '*Dockerfile' '*Dockerfile.*' '*.dockerfile')
    [ "$#" -gt 0 ] || { echo "no Dockerfiles; skipping"; exit 0; }
    command -v hadolint >/dev/null || { echo "install hadolint" >&2; exit 1; }
    hadolint "$@"
```

Drop the recipes for file types the repository will never have, and remove them from the two composite recipes. Add `'*.markdown'` or other patterns the repository uses. Exclude generated or vendored files in each tool's config file, not by editing the pattern list.

## Verify the gate fails

1. Run `just format-check-config lint-config` and confirm it exits 0.
2. Break one file per tool you added: indent a justfile recipe by two spaces, write `#Title` in a Markdown heading, or add `run: echo "${{ github.event.head_commit.message }}"` to a workflow. Confirm the matching recipe exits non-zero, then revert.
3. Run a recipe with the tool removed from `PATH` and confirm it prints the install message and fails.
4. Run the full gate and confirm it exits 0.

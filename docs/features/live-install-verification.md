---
kind: feature
status: draft
last_verified: 2026-12-13
actors: [human, llm]
surfaces: [skill]
source_paths:
  - plugin/skills/create-verification-skill/**
  - scripts/verification_receipt.py
  - scripts/check_live_links.py
  - scripts/practice_builds/live_links/**
  - scripts/practice_builds/receipts/**
---

# Verify an isolated install before installing live

Test the product's real installer in isolation and start the installed copy there before an approved live install. Start with the product's verification skill and its isolated install recipe.

## Agent Index

- **Kind:** feature
- **Status:** draft
- **Read when:** Planning or running isolated install verification, the live install, or the read-only capture.

## Sub-features

- `feat.live-install-verification` (`human` / `skill`) Verify the installed copy, install explicitly and capture live evidence.

## How to get to it

Use this flow in a product repository that adopts the [installed-copy checks](../../plugin/skills/agent-practice-builds/references/recipes.md). Its local verify-app skill names the installer, isolated recipe, and capture command.

## Driving it

### Exercise the installed copy in isolation

1. Declare the product surface in a feature doc with `install_kind` and repository-relative `source_paths` globs. Commit the feature doc with the change so the verifier can read it at the target commit.
2. From the clean commit, run the product's `just verify-install` recipe. Use `gui-sandbox` for Omarchy plugins and host config. Use a rootless Podman systemd container with the unprivileged `tester` user for systemd user units and CLIs. Run both flows if the installer ships a plugin and user units. Root and system installers need a VM and fall outside these recipes.
3. Run the real installer into a scratch HOME. Install copies of the artifacts. Run [the link scanner](check-live-links.md) against that HOME and require exit 0.
4. Start the installed runtime and exercise the feature. Record the commands and required screenshots or logs in a [`sandbox-install` receipt](verification-receipt.md). Keep the receipt and its artifacts outside Git.

For a plugin, launch the shell copy through the sandbox with the same scratch HOME and let the shell load the installed plugin. For user units, start each enabled unit and capture `Result=success` from the container's user bus. Record a smoke step for a CLI. Mark any host-only check you could not exercise as `Unrun` and give the reason.

### Install live with approval and capture the result

1. Run the product's live installer as a separate, approved step. Before writing to the real HOME, the installer checks that the checkout is clean and `verification-receipt` is available.
2. The installer verifies HEAD against the installed SHA and stops if verification fails. On first install, it uses the empty Git tree as the base. Resolve failures with the isolated install recipe before retrying.
3. Record the explicit install as `live-install`. Record a separate `live-capture` receipt with read-only evidence from the installed runtime. For a plugin, capture the bar and any popup the owner opened, and collect the shell log. For units, query status and timers, then collect the journal after the next scheduled run. For host config, capture the affected surface and query its state with `hyprctl`.
4. Compare the live capture with the approved sandbox screenshot where available. Include the receipt paths and observed differences in the install brief.

## Gotchas

Keep the capture read-only. For GUI surfaces, use screenshots and state queries. Leave reloads and input to the owner. A passing `sandbox-install` receipt establishes isolated install evidence. Cite `live-install` or `live-capture` when reporting live results.

For rootless Podman `systemd-user` runs, build the ephemeral verification image inside the trapped script with `--layers=false --force-rm` and remove its image ID with `podman rmi` in the `EXIT` trap after removing the container. This prevents leftover rootless overlay layers from breaking host backups while preserving the pinned Arch base image.

```sh manual feat.live-install-verification requires an adopting product, the isolated runtime and separate approval for the live install
```

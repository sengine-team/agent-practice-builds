---
kind: plan
status: draft
last_verified: 2026-12-13
---

# Install explicit copies, test them in isolation, and pin the evidence to a commit

Installers will deploy built or copied artifacts, never links into a git checkout. Each install runs first into an isolated target, then on the live desktop as a separate step, followed by a read-only look at the live surface. Every step writes a machine receipt tied to one commit. agent-ops refuses to pass or merge a change to a live surface without one, and the installer refuses to install a commit without one. This plan covers the rule, the isolated runtimes, the live step, the receipt format and the skill changes across seven repositories. It writes no product code.

## Agent Index

- **Kind:** plan
- **Status:** draft
- **Read when:** changing an installer, a desktop plugin, a systemd user unit or host config; adding Layer 3 install checks; building or consuming verification receipts; resolving why sandbox evidence differed from the live desktop.
- **Search terms:** no hot reload, live symlink, editable install, isolated install, gui-sandbox HOME, podman systemd, live capture, verification receipt, commit-pinned evidence, merge hold, verify-install, check-live-links.

## Goal

No change reaches the live desktop without an explicit install, and no explicit install happens without a passing isolated install of the same commit. A merge or checkout changes nothing a running program loads. Evidence for UI, plugin and install changes is a receipt pinned to a commit, not a prose claim.

## Architecture

- Rule 1: installers copy. `check-live-links` reports links and editable installs that point into a git work tree.
- Rule 2: the real installer first runs into an isolated target: gui-sandbox with a scratch HOME for shell plugins and host config, and a rootless podman container with systemd for user units and CLIs.
- Rule 3: the live install is its own command. It refuses a commit without a passing isolated-install receipt and ends with a read-only capture of the live surface.
- Rule 4: `verification-receipt record` writes `verification-receipt/v1` receipts, and `verification-receipt verify` is the one place that decides whether a change has the receipts it needs. agent-ops check-worker, integration, the agent-verify Stop hook and installers call verify, and nothing about receipts is stored outside the receipt files.
- Rule 5: the shared skills teach the flow, and setup-repo and suite-doctor flag repos and hosts that do not follow it.

## Tech Stack

- Python 3.12 standard library for `verification-receipt` and `check-live-links`, installed as copied scripts beside `wait-for-cpu`.
- gui-sandbox, Hyprland, quickshell and grim for shell plugins and host config.
- Rootless podman with systemd as PID 1 on a pinned Arch image for user units.
- Existing gates: `just ci`, Agent Practice Sprawl, Agent Practice Docs, agent-ops check-worker and the agent-verify Stop hook.

## Global Constraints

- Test installs never touch the live desktop session, the live user manager or the real HOME.
- Build the proof of concept in observe mode first. Turn on refusals only after the owner has seen the pilot's results.
- Keep receipts and screenshots out of git. They are specific to the machine.
- Store no merge state for receipts. A missing receipt is a refusal derived at merge time from verify on the current tip, so there is nothing to release.
- Changes to `agents/` go through `knowledge-remember propose`. Only the owner edits that folder.

## Inputs

The owner approved this work in oversee on 2026-12-13. The plan answers these records:

- Handoff h-20261213-2211-b14c: update build practice for no hot reload and live-install checks. The owner said "we need to update our build practice for that" and "any of my builds shouldn't be built to hot reload".
- Handoff h-20261213-2213-13af: correction. Test installs go into a container, a VM or an isolated-HOME gui-sandbox running the real omarchy-shell, never onto the live desktop. The owner said "shouldn't they install to a container or something that we can test in instead of on the desktop itself".
- Handoff h-20261213-2210-732c, item 2: commit-pinned verification receipts checked by agent-ops check-worker, agent-verify and integration.
- Handoff h-20261213-2209-d1ad, item b: fix the shared testing skills so live plugin checks are not skipped.
- Postmortem briefs b-20261213-2209-b4a3, checked at agent-quota f8e579f, and b-20261213-2211-0850, checked at agent-practice-builds 44668f8.
- Work in flight: the merge-hold dispatch d-20261213-2218-f950 in agent-practice-ops builds a hold store and a live-symlink backstop. This plan calls it "the merge-hold work". Handoff h-20261213-2211-7f8c changes agent-quota's installer to copy its plugin.

Facts below were checked on omarchy-main on 2026-12-13 between 17:00 and 17:40 EST. The checkouts read were agent-practice-builds at 44668f8, agent-practice-architecture at a90ff6e, agent-practice-ops at 6327c24 and agent-plugins at f3ad9df, each its `master` at the time.

## What the checks found

**The live bar itself runs from a git checkout.** The running process is `quickshell -n -p /mnt/work/projects/omarchy-dock-exclusive/shell`, and `PATH` puts `/mnt/work/projects/omarchy-dock-exclusive/bin`, which holds `omarchy-shell`, ahead of the system copy. Any commit checked out there changes the live shell, and no symlink is involved.

**Many live runtime paths link into checkouts.** These links exist today:

| Runtime path | Points into | Kind |
| --- | --- | --- |
| `~/.config/omarchy/plugins/ntw.swap-default-agent-automatically` | `/mnt/work/projects/agent-quota/plugin` | shell plugin |
| `~/.config/omarchy/plugins/ntw.cheatsheet` | `/mnt/work/projects/omarchy-cheatsheet` | shell plugin |
| `~/.config/systemd/user/agent-quota-{tick,purge}.{service,timer}` | `/mnt/work/projects/agent-quota/systemd/user/` | user units |
| 11 more files in `~/.config/systemd/user/` | `machine-configuration-omarchy-main`, `household`, `project-zomboid` | user units |
| 10 files in `~/.local/bin/` | `machine-configuration-omarchy-main`, `pgdp`, `herdr-local-install`, `local-generation-services` | binaries |
| `~/.claude/skills/setup-repo`, `migrate-repo` | `/mnt/work/projects/agent-plugins/marketplace/plugins/repo-setup/skills/` | agent skills |

agent-quota's `install.sh` also runs `uv tool install --editable` at line 141, so its CLI runs checkout code too. Two plugin links already follow the copy pattern: `remote-approval.auth-cards` points at the versioned copy `~/.local/share/auth-cards/0d758ba/plugin`, and `io.voxtype.settings` points into `/usr/share`.

**gui-sandbox does not isolate HOME, and the shell reads plugins from HOME.** The gui-sandbox README, section "What the sandbox does not keep apart", says apps run with the real `HOME` and only the XDG directories are private. omarchy-shell's `services/PluginRegistry.qml:12` builds `pluginsDir` from `Quickshell.env("HOME")`, not from `XDG_CONFIG_HOME`. So a shell started in gui-sandbox without a HOME override loads the live plugin directory.

**Installers that ship a plugin often also enable units.** agent-quota's `install_bar_only` runs `systemctl --user daemon-reload` and `systemctl --user enable --now` at `install.sh:193-194`. Run on the host with only HOME changed, that still talks to the live user manager.

**setup-repo already checks for verify-app, but only for some repos.** setup-repo `SKILL.md:146` and its Offer 4 check `verify_app_skill_present` and `feature_map_present` for "app, CLI, MCP, or service" repos. A plugin, unit or host-config repo matches none of those words, and the check is an offer, not a flag. b-20261213-2211-0850 said setup-repo never mentions verify-app; that part is out of date.

**agent-ops already merges only on an explicit gate pass.** Commit 372576a in agent-practice-ops makes `tick-dispatches` merge only after an info brief that says "gate: pass", and hold while any decision or blocker brief is open for the run.

## Sandbox evidence used the real Commons/Ui, and the QML tests used stubs

Both briefs are right about different evidence. The worker transcript for dispatch d-20261213-1708-5c74 shows two kinds:

- The 17 offscreen QML tests ran `qmltestrunner -import plugin -import tests/qml/stubs`. They used the stubs in `tests/qml/stubs/qs/Commons` and `tests/qml/stubs/qs/Ui`. b-20261213-2209-b4a3 describes these.
- The two gui-sandbox screenshots ran a harness in the worker's scratchpad. The harness linked `Commons` and `Ui` to `/mnt/work/projects/omarchy-dock-exclusive/shell/`, the same tree the live bar runs. It loaded `plugin/` through a hand-written `shell.qml` with its own `PanelWindow`, and a fake `agent-quota` printed a saved snapshot. b-20261213-1722-1680 describes these.

So b-20261213-2209-b4a3 item 8 is wrong to say the screenshots used stubbed Commons/Ui. The real gap is different. The harness replaced the shell's own bar, plugin loader and popup placement. It ran the plugin from the worktree, not from an installed copy, and nobody recorded the shell tree's commit or dirty state. Rule 4's receipt records the shell tree and requires the real shell's own entry point.

## Rule 1: installers deploy explicit copies

An installer copies or builds what it deploys. A change in a git checkout must never reach a live runtime path until someone runs the installer again.

The rule covers any path a running program watches or loads. It forbids:

- A symlink from a runtime path into a git work tree, at any depth.
- Editable installs: `uv tool install --editable`, `pip install -e` and `npm link`. A plain `cargo install --path` or `uv tool install <path>` copies, so it is allowed.
- A unit whose `ExecStart` runs a script inside a git work tree.
- Running a program straight from a checkout as the live instance, as `quickshell -p <checkout>` does, or putting a checkout's `bin/` on `PATH`.

The allowed form is a versioned copy, such as `~/.local/share/<tool>/<sha>/`, with the runtime path linking to that copy. The installer prints the source commit and records it in its install state, as auth-cards already does.

### Deterministic check: `check-live-links`

A new Builds command, `check-live-links`, reports what breaks Rule 1. `./install.sh` and `just install-cpu-gate` install it beside `wait-for-cpu`.

`check-live-links home <dir> [--repo <path>] [--allow-file <file>]` checks these places and reports each finding whose target lies inside a git work tree:

| Place | Finding |
| --- | --- |
| Symlinks under `<dir>/.config/omarchy/plugins`, `<dir>/.config/systemd/user`, `<dir>/.local/bin`, `<dir>/.claude/skills` and `<dir>/.agents/skills` | the link and its resolved target |
| Units in `<dir>/.config/systemd/user` | an `ExecStart` that resolves into a work tree |
| `<dir>/.local/share/uv/tools/*/` | an editable uv tool, from its `uv-receipt.toml` or a `direct_url.json` with `"editable": true` |
| `PATH`, only when `<dir>` is the caller's real `$HOME` | an entry inside a work tree |
| The caller's own `quickshell` and `qs` processes, only when `<dir>` is the real `$HOME` | a `-p` argument inside a work tree |

`pip install -e`, `npm link`, hook directories that differ per tool and units outside `~/.config/systemd/user` stay a manual review item, because the inventory has no such finding today. The `verify-install` recipe section in `recipes.md` names them.

- With `--repo`, it reports only targets inside that repo.
- It exits 0 when it finds nothing, 1 when it finds a violation, and 2 on a usage error. It prints one line per finding, `<runtime path> -> <target> (<kind>)`. The text is for people. Consumers act on the exit code alone and pass the text through unparsed.
- The allow file excuses findings while repos migrate. Each entry is keyed by the absolute runtime path and needs a `reason`. The command reads `${XDG_CONFIG_HOME:-$HOME/.config}/agent-practice/live-links-allow.toml` only when `<dir>` is the caller's real `$HOME`. For any other directory it reads no allow file unless `--allow-file` is given. So the isolated install test never inherits the live allowlist.

The isolated install test runs it against the scratch HOME after the real installer runs, so a repo fails its own `just verify-install` when its installer links. On the live host, `suite-doctor.sh` runs `check-live-links home "$HOME"` and shows the findings, so existing links surface without blocking anyone.

The merge-hold work refuses a merge whose diff touches a path that a live symlink points into. That refusal is a backstop for links that remain while repos migrate. It keeps its own walk, because it must match link targets against the diff and `check-live-links` gives only an exit code and text. Unit O2 widens that walk's roots beyond `~/.config` to the places in the table above.

## Rule 2: test the real install in an isolated target first

Before any live install, run the repo's real installer into an isolated target, start the real runtime there, and capture what it shows. Each kind of artifact uses the runtime that best matches the live one:

| Artifact | Isolated runtime | Why this one | Rejected |
| --- | --- | --- | --- |
| omarchy-shell plugin or bar widget | gui-sandbox with a scratch HOME | The shell needs a compositor, the GPU, the theme and the real Qt build. gui-sandbox reuses all of them. HOME must change because the shell finds plugins under `$HOME/.config/omarchy/plugins`. | A container has no compositor, theme or GPU. No Arch or Omarchy VM exists: SimBox runs only the macOS guest `macos26`, and the Windows VM is dockurr/windows. Building one is a new service. |
| systemd user units, timers, CLI installers | Rootless podman container with systemd as PID 1 and an unprivileged user with lingering on | The test needs a user manager of its own. gui-sandbox runs inside the live user manager's slice, and a scratch HOME does not change which manager `systemctl --user` talks to. | gui-sandbox would start units in the live manager. A VM costs minutes per run for no added fidelity. |
| Host config: Hyprland binds and rules, GTK, themes | gui-sandbox with `--seed` and `--hypr-include`, as the machine rule already requires | The config installer writes into the sandbox's private `XDG_CONFIG_HOME`. | A container cannot show the compositor result. |
| Root or system installers: pkexec, polkit, `/etc`, boot units | Out of scope | Needs a VM. See open question 3. | None chosen yet. |

An installer that ships both a plugin and units, like agent-quota's, runs both flows. The plugin flow proves the plugin, and the container flow proves the units.

### The omarchy plugin flow

The flow uses `gui-sandbox launch --home DIR`, added by unit M1. That option makes DIR the HOME of the launched program and sets `XDG_CONFIG_HOME`, `XDG_DATA_HOME`, `XDG_STATE_HOME`, `XDG_CACHE_HOME` and `XDG_BIN_HOME` under it. It puts `DIR/.local/bin` and a shim directory first on `PATH`. The shim directory holds a `systemctl` that logs its arguments to `DIR/systemctl.log` and exits 0, so a `systemctl` called by name never reaches the live user manager. M1 also seeds what the shell reads from HOME: `~/.config/fontconfig/fonts.conf`, the current theme and `~/.config/omarchy/shell.json`.

1. Copy the shell tree the live bar runs into scratch. Record its path, commit and dirty state, and the copy's path.
2. `gui-sandbox up`. Every later step runs against this sandbox.
3. Make a scratch HOME and run the repo's real installer in the same environment the shell will get, with `gui-sandbox env-home <id> DIR -- ./install.sh --bar-only`. M1 adds `env-home`. Besides the `--home` settings, it points `WAYLAND_DISPLAY`, `HYPRLAND_INSTANCE_SIGNATURE` and `DBUS_SESSION_BUS_ADDRESS` at the nested sandbox, so the installer cannot reach the live compositor or session bus.
4. Run `check-live-links home DIR --repo .`. It must exit 0.
5. `gui-sandbox launch <id> --home DIR -- quickshell -n -p <shell copy>`. This is the shell's real entry point with its real plugin loader. Fixtures may replace the plugin's data only through a test hook the plugin documents, never by editing the installed copy.
6. Run `omarchy plugin validate` on the installed copy. Capture with `gui-sandbox exec <id> -- grim`, and keep the shell log.
7. `gui-sandbox down <id>` in a `trap`.

The shim and the redirected variables catch tools called by name. A call by absolute path, such as `/usr/bin/systemctl`, is not intercepted. The `verify-install` recipe section tells installers to call tools by name, and the container flow is the real test for units.

Each step runs under `verification-receipt record`, described in Rule 4, so the receipt holds every command.

### The systemd user unit flow

Unit B6 builds a pinned Arch image with systemd, `uv`, `check-live-links` and the repo's declared runtime dependencies, from `containers/systemd-user/Containerfile` in this repo. The pin is the base image digest.

1. Start the image with `podman run --systemd=always`. Create user `tester` with lingering on.
2. Copy the checkout at the receipt commit into the container, owned by `tester`.
3. Enter `tester`'s session with `systemd-run --machine=tester@.host --user --pipe --wait -- <command>`. A plain `podman exec -u` gives no user bus, so `systemctl --user` would fail.
4. In that session, run the real installer, then `systemd-analyze --user verify` on each installed unit, `systemctl --user start <unit>`, and `systemctl --user show -p Result,ExecMainStatus <unit>`.
5. Run `check-live-links home /home/tester` inside the container.
6. Mark units that need host-only resources, such as the GPU or `/mnt/work`, as `Unrun (<reason>)` rather than mounting live paths into the container.

The flow stays in `just verify-install`, outside `just ci`, because it needs podman and a pulled image. `systemd-analyze verify` also fails when an `ExecStart` binary is missing, so it runs only inside the container where the installer has put the binaries.

### Where each piece lives

Builds ships the recipe shapes in `recipes.md`, `check-live-links`, the receipt command and the unit image. machine-configuration-omarchy-main ships `gui-sandbox launch --home` and `env-home`, because the seeding list belongs to this machine's shell. Each product repo wires its own `just verify-install`. For agent-quota that is handoff h-20261213-2209-d1ad item a.

## Rule 3: install live only as its own step, then look without touching

The live install is an explicit command, `just install` or `./install.sh`, and it checks its own precondition. The check applies only when the target HOME is the user's real home, from `getent passwd "$USER"`, so the isolated flows can run the same installer into a scratch HOME. For a live install, before writing anything, the installer:

- refuses when `git status --porcelain` is not empty, so uncommitted edits never go live under HEAD's receipt;
- refuses when `verification-receipt` is not on `PATH`;
- runs `verification-receipt verify --sha HEAD --base <installed sha>` and stops with its output on a non-zero exit. `<installed sha>` is the commit in the install state, or the empty tree on a first install.

Section "Carry a receipt to a later commit" below explains how a tip receipt covers the integration commit. When it does not, the person or worker doing the live install runs `just verify-install` at the integration commit first. The installer's refusal message names that command. agent-ops cannot run it, because the plugin flow needs the desktop.

Once Rule 1 holds for a repo, a merge or checkout cannot change the live desktop, so the merge hold and the install approval become two separate decisions. Until the shell itself is installed as a copy by unit SH1, a merge into `omarchy-dock-exclusive` still changes the live bar. Enforcement in rollout step 3 waits for SH1.

After the live install, take a read-only capture of the live surface with live data:

- Shell plugin: a `grim` screenshot of the bar region and of the open popup if the owner opened it, plus the shell log since the install. No reload, no `--set` and no synthetic input.
- systemd user unit: `systemctl --user show` and `list-timers` for the installed units, and `journalctl --user -u <unit> --since <install time>` after the next scheduled run.
- Host config: a screenshot of the affected surface and `hyprctl` queries. No `hyprctl reload` and no keyword writes.

Compare the capture with the approved sandbox screenshot and report the difference in the install brief. The live data differs, so this is a judgment, not a pixel comparison. The brief shows the capture, not a byte comparison of installed files.

### Exception text for the live-session bans

These lines forbid any use of the live session today. Each gets the same exception sentence:

- `plugin/skills/agent-practice-builds/references/recipes.md:557`, "never the live desktop session".
- `plugin/skills/property-ui-testing/SKILL.md:32` and `:69`, "Do not mix a live desktop session into the run" and "Keep every run off the live desktop session".
- The omarchy-main machine file rule "Test GUI apps and desktop config in gui-sandbox". Only the owner edits `agents/`, so unit K1 sends this one as a `knowledge-remember propose` with target `agents/machines/omarchy-main.md`.

The sentence: "Exception: after an explicit live install that passed its isolated-install receipt, take a read-only capture of the live surface: screenshots, logs and state queries only. Send no input, reload, restart, config write or property-UI run to the live session."

## Rule 4: commit-pinned receipts

A receipt is a JSON file that a command writes as it runs a check. It proves that given commands, at one commit, exited with given statuses and produced files with given hashes. Prose claims and screenshots from another commit no longer count as evidence.

Receipts stop skipped steps and stale evidence. They do not stop an agent that sets out to forge one, since every file is local and writable. A forged receipt is a deliberate act that review can catch, while today's gap is an honest skip that nothing catches.

### Format: `verification-receipt/v1`

```json
{
  "schema": "verification-receipt/v1",
  "repo": "agent-quota",
  "sha": "<40-character HEAD>",
  "tree_clean": true,
  "stage": "sandbox-install",
  "install_kind": "omarchy-plugin",
  "surface": "omarchy-bar-plugin",
  "runtime_source": {"path": "/mnt/work/projects/omarchy-dock-exclusive/shell", "sha": "<40 hex>", "dirty": false, "copy": "<scratch>/shell"},
  "commands": [
    {"step": "install", "argv": ["gui-sandbox", "env-home", "aq1", "<scratch>/home", "--", "./install.sh", "--bar-only"],
     "cwd": ".", "exit": 0, "stdout": null,
     "started": "2026-12-13T17:30:01-05:00", "ended": "2026-12-13T17:30:09-05:00"}
  ],
  "artifacts": [
    {"kind": "screenshot", "path": "shots/bar.png", "sha256": "<64 hex>"}
  ],
  "created": "2026-12-13T17:30:15-05:00",
  "producer": "verification-receipt 1"
}
```

- `schema` names the format and its major version. A reader rejects any major version it does not know.
- `repo` is the basename of the main worktree, from the parent of `git rev-parse --path-format=absolute --git-common-dir`. A dispatch worktree's own directory name is never used.
- `sha` is the full `HEAD`. `record` writes nothing unless `HEAD` equals that sha and `git status --porcelain` is empty both before and after every command, so `tree_clean` is always true in a written receipt. It stays in the file so a consumer can assert it. The same rule applies to `--append`.
- `stage` is one of `sandbox-install`, `live-install` and `live-capture`.
- `surface` is the stem of the feature doc that declares the live surface, such as `omarchy-bar-plugin` for `docs/features/omarchy-bar-plugin.md`.
- There is no runtime field. The runtime follows from `install_kind` for `sandbox-install`, as Rule 2's table and the required steps below fix it, and the two live stages always run on the host.
- `runtime_source` records the runtime the surface ran in: `path` is where it came from, a checkout today or the installed versioned copy after unit SH1; `sha` and `dirty` describe that tree, or name the installed version; `copy` is the scratch copy that was launched. It is required for `omarchy-plugin` and absent for the other kinds.
- `commands[].step` names what each command proves. The required steps are listed under "Requirement rule" below.
- `commands[].stdout` is null, or the relative path of an artifact holding the command's captured standard output. `record --capture-stdout` fills it.
- `artifacts[].path` is relative to the receipt's own directory. A consumer recomputes `sha256` and rejects a mismatch or a zero-byte file.
- Times are ISO 8601 with offset.

### Storage

Receipts live at `${XDG_STATE_HOME:-$HOME/.local/state}/agent-practice/receipts/<repo>/<sha>/<stage>--<surface>.json`. Their artifacts live in the same directory, copied in at write time. They stay out of git because screenshots are binary and specific to the machine.

Two existing stores stay separate. `~/.local/state/agent-ops/screenshots/<run>/` stays for briefs, and a brief now cites the receipt path. agent-ops' `prebrief_receipt` store under `~/.local/state/agent-ops/prebrief/` caches a Sprawl pass for a worktree's tree fingerprint, dirty changes included. Its key and meaning differ, so unit O1 adds receipts as a new check-worker source and does not reuse that store.

### Producer: `verification-receipt record`

`verification-receipt record --stage <s> --surface <stem> --install-kind <k> --step <step> [--runtime-source <dir>] [--artifact <path>]... -- <command> [args...]` runs the command, records its exit status and times, then copies and hashes each artifact. It writes the receipt even when the command fails, with the real exit status, and exits with the command's status. `--append <receipt> --step <step> -- <command>` adds one more command to an existing receipt, so one receipt can hold the install, the link check, the launch and the capture.

### Requirement rule and `verification-receipt verify`

`verification-receipt verify --repo <path> --sha <sha> --base <ref>` decides which `sandbox-install` receipts a change needs and whether they pass. v1 records `live-install` and `live-capture` receipts but does not verify them. They are evidence that people and skills cite by path, as Rule 5 describes for verify-user-flow.

**Live-surface paths.** verify finds them in two ways, so a repo cannot skip the rule by leaving out a feature doc:

- Built-in signals, fixed globs that live only in `verification-receipt`: `plugin/**` when `plugin/manifest.json` exists, `systemd/user/*.service`, `systemd/user/*.timer` and `install.sh`. Other installed files are covered only through a feature doc's `source_paths`. `verification-receipt surfaces --repo <path>` exits 1 when a repo has any built-in live-surface path and 0 when it has none, so setup-repo asks it instead of keeping its own copy of the globs.
- Feature docs. Each `docs/features/*.md` may set two new frontmatter keys: `install_kind`, one of `omarchy-plugin`, `systemd-user`, `host-config` and `cli`, and `source_paths`, a list of globs relative to the repo root.

**What is required.** If the diff from `<base>` to `<sha>` touches a feature doc's `source_paths`, a receipt for that surface is required. If it touches a built-in live-surface path that no feature doc's `source_paths` covers, verify fails with `uncovered: <path>`. The fix is to add or extend a feature doc.

**What a receipt must hold.** verify rejects a receipt whose `schema` major version is unknown, whose `repo` differs from the repo it was looked up for, or whose `sha` is neither the requested sha nor the ancestor used under "Carry a receipt to a later commit". Every command must have exited 0. The `link-check` step's directory must equal the scratch HOME the `install` step used: the `<dir>` of `gui-sandbox env-home`, or `/home/tester` in the container. verify matches a step's argv after stripping one allowed wrapper: `gui-sandbox env-home <id> <dir> --`, `gui-sandbox launch <id> --home <dir> --`, `gui-sandbox exec <id> --` or `systemd-run --machine=tester@.host --user --pipe --wait --`. Each `install_kind` also needs these steps:

| `install_kind` | Required steps |
| --- | --- |
| `omarchy-plugin` | `install`, whose argv starts with the repo's installer; `link-check`, whose argv is `check-live-links home <scratch> --repo <repo>`; `launch`, whose argv runs `quickshell` with `-p` equal to `runtime_source.copy`; `validate`, running `omarchy plugin validate`; and at least one screenshot artifact |
| `systemd-user` | `install`; `link-check`; `unit-start` for each unit the installer enabled, each with a `stdout` artifact from `systemctl --user show -p Result` that contains `Result=success` |
| `host-config` | `install`; `link-check`; at least one screenshot artifact |
| `cli` | `install`; `link-check`; `smoke`, running the installed command |

The wrappers fix the runtime: an `omarchy-plugin` or `host-config` receipt must use the gui-sandbox wrappers, and a `systemd-user` or `cli` receipt must use the `systemd-run --machine=tester@.host` wrapper.

**Exit status.** verify exits 0 when every required receipt passes, 1 when one is missing, failed, rejected or uncovered, and 2 on a usage error. It prints one line per problem for people. Consumers act on the exit code.

Keeping the rule inside one command means no consumer parses receipts itself. Agent Practice Docs ignores frontmatter keys it does not know, so `agent-practice-docs check --strict` still passes. Unit B4 proves that on a fixture.

### Carry a receipt to a later commit

A receipt names one exact sha, but later commits often do not touch the surface, such as the feature-doc update that verify-user-flow asks for after verification. verify accepts a receipt for an earlier sha `<r>` as covering `<sha>` when `<r>` is an ancestor of `<sha>` and `git diff --quiet <r> <sha> -- <surface paths>` succeeds. The surface paths are the surface's `source_paths` plus every built-in live-surface path. Otherwise the isolated install reruns at the new sha.

The same rule lets the dispatch tip's receipt cover the integration commit that merged it, when the merge changed none of those paths. The installer's precondition in Rule 3 depends on it.

### Consumers

| Consumer | Repo | What it does with receipts |
| --- | --- | --- |
| `agent-ops check-worker`, module `agent_ops.prebrief_audit` | agent-practice-ops | Runs verify for the worktree against its merge base. A config key `[receipts] mode` in `~/.config/agent-ops/config.toml` takes `observe`, the default, or `enforce`. In `observe` a failure is a warning line. In `enforce` it is a finding the worker must clear before filing "gate: pass". |
| `tick-dispatches` and `integrate`, modules `agent_ops.dispatch_worktree` and `agent_ops.landing` | agent-practice-ops | Run the same verify on the current dispatch tip at merge time, under the same `mode`. In `enforce`, a non-zero exit refuses the merge with reason `receipt-missing` and the verify output. Nothing is stored, so there is no hold to release. The next tick verifies the then-current tip again. |
| `offload_return`, module `agent_ops.offload_return` | agent-practice-ops | Copies the receipt directory for the returned tip from the offload host, so verify on main can see it. |
| agent-verify Stop hook | the maintained checker in `pdomain-ocr-cli`, plus the agent-verify skills | A new profile key, `receipts = true`, makes the checker run verify when a change matches its `paths`. It follows the profile's `mode`, so it starts in `observe`. |
| `create-verification-skill` | agent-practice-builds | The verify-app **Evidence** section writes receipts with `verification-receipt record`, and **Live install** names the capture command. |
| `verify-user-flow` | agent-practice-architecture | Step 5 cites receipt paths as evidence and states each one's source. |
| Installers | each product repo | Run verify as the live-install precondition in Rule 3. |

### Composing with the merge-hold work

The merge-hold work owns the hold store, its CLI, the `hold: <reason>` brief line and the live-symlink backstop. Receipts never enter that store. A stored hold would be wrong here: the store dedupes on key, reason and source, a released hold never reopens for that key, and a release needs owner or lead authority. So after one release, a later tip of the same dispatch without a receipt would merge.

Instead, `tick-dispatches` and `integrate` derive `receipt-missing` at merge time from verify on the current tip, next to the hold-store check. The owner's review hold stays a separate `hold: owner-review` line, released only by a recorded release. A passing receipt never releases an owner hold.

## Rule 5: skill changes

| Skill | Repo | Change |
| --- | --- | --- |
| `agent-practice-builds` `SKILL.md` and `references/recipes.md` | agent-practice-builds | Add "Install explicit copies" with Rule 1 and `check-live-links`. Next to `just smoke`, add a `just verify-install` recipe section with the plugin and unit flows and the manual-review list. Add the Rule 3 live step and precondition, and the exception sentence at `recipes.md:557`. |
| `property-ui-testing` | agent-practice-builds | Add the exception sentence at lines 32 and 69. State that property runs never use the live-capture exception. |
| `create-verification-skill` | agent-practice-builds | Interview question 5, **Isolate**, asks how the installed copy goes live and which Rule 2 runtime tests it. Add a fixed **Live install** section: the install command, the isolated-install recipe, the read-only capture command and the receipt stages. **Evidence** names receipts. Seed `install_kind` and `source_paths` in feature docs for live surfaces. |
| `route-task` | agent-practice-builds | The feature chain ends with `just verify-install` and the live capture when the change touches a live-surface path. |
| `verify-user-flow` | agent-practice-architecture | Step 5 records each piece of evidence's source. Receipt sources are the three stages, `sandbox-install`, `live-install` and `live-capture`. Non-receipt sources are `offscreen-test` and `sandbox-harness`, marked as not receipts. An "installed" or "live" claim accepts only `live-install` or `live-capture`. Step 5's phrase "Only after live verification passes" becomes "Only after verification in the running build passes", and a feature doc with `install_kind` is written before the live install, since verify reads it. |
| `setup-repo` and `migrate-repo` | agent-plugins, `marketplace/plugins/repo-setup` | `setup_repo.py detect` adds `live_surface_present`, from the exit code of `verification-receipt surfaces`, and `verify_install_recipe_present`. Without `verification-receipt` installed it records a named degradation. Phase 6 and Offer 4 cover these repos as well as "app, CLI, MCP, or service" repos. The final report flags a missing verify-app or `verify-install` even when the offer is declined. migrate-repo inherits this through setup-repo. |
| `suite-doctor.sh` | agent-practice-suite | Add a `live-links` finding when `check-live-links home "$HOME"` exits 1, and show its output unchanged. |
| `omarchy-make-plugin` | omarchy-local-dev | Not edited here. Open question 5. |

## New wire formats

1. `verification-receipt/v1`: the receipt JSON above, the receipt directory layout, and the `verify` and `surfaces` exit codes. This is the one new shared contract, and the only one the budget counts.
2. Feature doc frontmatter keys `install_kind` and `source_paths`. They extend an existing schema, and old readers ignore them, so the budget does not count them.
3. `check-live-links` is not a format. Its consumers read only the exit code and show the text unchanged. Its allow file is local configuration read by that command alone, like `host.toml`.

## Units

Units in this repository. New modules appear as `unassigned` until their unit adds the module to `agent-practice-sprawl.toml`.

| id | title | modules | depends_on | skeleton | check |
| --- | --- | --- | --- | --- | --- |
| B1 | Add `verification-receipt record` and `verify`, with fixture tests and the `verification-receipt` module | unassigned, tests | - | yes | `just test tests/test_verification_receipt.py` |
| B2 | Add `check-live-links home`, with fixture homes and the `live-links` module | unassigned, tests | - | no | `just test tests/test_check_live_links.py` |
| B3 | Install both commands from `./install.sh` and `just install-cpu-gate`; raise `installer-stage-tests` from 115 to measured +15% | installer-tests, installer-stage-tests | B1, B2 | no | `just test tests/test_install_stage.py` |
| B4 | Skill text for Rule 1, `verify-install` recipes, live step, precondition and exceptions, Live install section and route-task chain; prove `install_kind` passes `check --strict` | plugin, tests | B1, B2 | no | `just test tests/test_skills.py && just docs` |
| B5 | Feature docs for both commands and the live-install flow in `docs/features/` | unassigned | B1, B2, B4 | no | `just verify-features` |
| B6 | Pinned systemd user image, `containers/systemd-user/Containerfile`, and the container flow in `recipes.md` | unassigned | B2, B3 | no | a container run of the flow on a fixture unit |

### Units in other repositories

| id | repo | title | module | depends on | check |
| --- | --- | --- | --- | --- | --- |
| O1 | agent-practice-ops | check-worker runs verify, with `[receipts] mode` defaulting to `observe` | `agent_ops.prebrief_audit` | B1, B3 | `just test plugin/tests/test_prebrief_audit.py` |
| O2 | agent-practice-ops | `tick-dispatches` and `integrate` refuse with `receipt-missing` from verify on the current tip, storing nothing; the merge-hold detector's own walk widens its roots; `offload_return` copies receipts | `agent_ops.dispatch_worktree`, `agent_ops.landing`, `agent_ops.offload_return` | B1, B2, B3, merge-hold work | `just test plugin/tests/test_dispatch_worktree.py plugin/tests/test_integrate.py plugin/tests/test_offload_return.py` |
| A1 | agent-practice-architecture | verify-user-flow step 5 evidence sources and wording | skill text only | B1 | `just ci` |
| R1 | agent-plugins | `setup_repo.py detect` live-surface fields from `verification-receipt surfaces`; setup-repo Phase 6, Offer 4 and final report | `marketplace/plugins/repo-setup`, unassigned there | B1, B3 | the repo-setup tests through `just test` |
| S1 | agent-practice-suite | `suite-doctor.sh` live-links finding | `doctor` | B2, B3 | `bash tests/test_suite_doctor.bash` |
| M1 | machine-configuration-omarchy-main | `gui-sandbox launch --home DIR`, `env-home <id> DIR` with the sandbox's display and bus variables, the `systemctl` shim and shell seeding | gui-sandbox | - | the gui-sandbox self-test |
| SH1 | omarchy-dock-exclusive, owned by the omarchy division | Install the shell and its `bin/` as a versioned copy and point the bar's launcher and `PATH` at it | shell launcher | B2, B3 | `check-live-links home "$HOME"` reports no shell finding |
| V1 | pdomain-ocr-cli and the agent-verify skills | `receipts = true` profile key in the maintained checker | `agent_verify` | B1, B3 | `tests/test_agent_verify_hook.py` |
| P1 | agent-quota, handoffs h-20261213-2209-d1ad item a and h-20261213-2211-7f8c | Copying installer with the verify precondition, `just verify-install`, verify-app with Live install, feature doc with `install_kind`; first real consumer | product repo | B1, B2, B3, B6, M1 | `just verify-install`, then a live-capture receipt |
| K1 | shared knowledge | Proposal for the omarchy-main machine-file exception sentence | `agents/machines/omarchy-main.md` | B4 | `knowledge-review` approval |

### Size estimates

Agent Practice Sprawl counts only `**/*.py` in this repository, so skill text, the Containerfile and recipes do not count.

| Repo and module | New Python lines, source + tests | Notes |
| --- | --- | --- |
| builds `verification-receipt`, new | 330 + 270 | `scripts/verification_receipt.py` and its shim. The schema, repo, sha and scratch-directory checks add about 15 source lines, and the `surfaces` subcommand about 10. Cutting `--json`, the runtime field and `bytes` removes about 35. |
| builds `live-links`, new | 170 + 130 | `scripts/check_live_links.py` and its shim, without `pip install -e` and `npm link` detection |
| builds `installer-stage-tests` | 0 + 20 | Two more installed names; budget raise in B3 |
| ops `agent_ops.prebrief_audit` | 40 + 60 | Budget 884; O1 checks headroom |
| ops `agent_ops.dispatch_worktree`, `agent_ops.landing`, `agent_ops.offload_return` | 50 + 70 | A derived refusal stores nothing, so it is smaller than a stored hold |
| agent-plugins repo-setup | 30 + 40 | Detection only, through `verification-receipt surfaces` |
| suite `doctor`, Bash | 20 + 30 | Budget 1256 |

## Rollout: observe first, enforce after the owner sees results

The owner's standing preference is a working proof of concept before gates and hash pinning. So:

1. **Observe.** Land B1 to B6, O1 with `[receipts] mode = "observe"`, R1, S1 and M1. Pilot on agent-quota, unit P1, with the full flow: isolated install, receipt, explicit live install and live capture. O1 and V1 report a missing receipt but do not block. The installer precondition in P1 does block, because the owner already forbade untested live installs.
2. **Owner review.** File the pilot's receipts and screenshots in a brief. The owner decides whether to enforce.
3. **Enforce.** Only after SH1 lands, switch `[receipts] mode` to `enforce`, which turns on O2's merge-time refusal. V1 moves to `mode = "enforce"` only through `proving-agent-verify`.
4. **Migrate links.** Repos in the live-links table move to copying installers one at a time, each through its own isolated-install test. The table in "What the checks found" is the inventory.

## Complexity budget

| item | budget | planned | over by | reason |
| --- | --- | --- | --- | --- |
| new modules or packages | 6 | 2 | 0 | `verification-receipt` and `live-links` in this repo; other repos change existing modules |
| new external services or daemons | 0 | 0 | 0 | The podman container and gui-sandbox run per check and stop afterwards |
| new protocols or wire formats | 0 | 1 | 1 | `verification-receipt/v1` is a new shared contract read by agent-ops, agent-verify, installers and the skills; the owner asked for commit-pinned receipts in h-20261213-2210-732c |
| new abstraction layers or wrappers around a framework | 0 | 0 | 0 | None |
| new lines | 1100 | 920 | 0 | Python in this repo: 500 source and 420 test lines across the two new modules and the installer test; 1000 lines before the cuts that expert opinion b-20261213-2238-e826 suggested |

Overseer approved over-budget items: agent-practice: 2026-12-13: "One new wire format, verification-receipt/v1, granted on expert b-20261213-2238-e826 with its four required changes."

The grant is lead decision b-20261213-2239-27ba, under the agent-practice Sprawl delegation b-20261213-1704-8cf7. Its scope line is `plan-budget:docs/plans/2026-12-13-live-install-verification.md=agent-practice`. The four changes it required are in this plan: `receipt-missing` is a refusal derived at merge time, the merge-hold detector keeps its own walk, verify's rejections and its limit to `sandbox-install` are stated, and the totals are corrected with the suggested cuts.

## Library search

not needed: the receipt is a flat JSON file written with the standard library's json and hashlib, and the link check reads symlinks with os and pathlib. The in-toto attestation format was considered for receipts. It is open question 4, in case receipts ever leave this machine.

## Open questions

1. **Does the rule cover the machine config repo?** 8 units and 7 binaries link into `machine-configuration-omarchy-main`, and `~/.config/user-tmpfiles.d/agent-scratch.conf` does too. They are the owner's builds. Recommendation: keep them linked, excused in the allow file with reason "rollout gates changes", until `rollout` copies. The shell is covered by unit SH1.
2. **Are agent skills runtime paths?** `~/.claude/skills/setup-repo` and `migrate-repo` link into the agent-plugins checkout, so a checkout there changes agent behavior at once. Recommendation: yes. `check-live-links` reports them, and migrating them belongs to the agent-plugins installer.
3. **Which VM, if any, for root installers?** No Arch guest exists. Recommendation: defer until a root installer needs Layer 3 proof.
4. **in-toto instead of a custom receipt?** in-toto Statement v1 with a custom predicate would carry the same fields. Recommendation: keep v1 local and flat. Revisit if receipts must cross machines beyond the offload copy in O2.
5. **Who changes `omarchy-make-plugin`?** It lives in `omarchy-local-dev` and tells agents that saving a file reloads the live bar. Recommendation: the omarchy division adds a note that plugins are installed as copies and checked with the live capture, or raises it upstream through `omarchy-contribute`.
6. **Owner hold versus receipt.** Should a passing `sandbox-install` receipt be enough to merge a plugin change when no owner hold is set? Recommendation: yes, but only after SH1 and the repo's own copying installer land, since only then does a merge leave the live desktop unchanged. The live install stays a separate approval.
7. **Should the live install compare shells?** The expert opinion suggests a later check: at live install, compare the receipt's `runtime_source.sha` with the shell the live bar runs. Recommendation: add it after SH1, when the live shell has a recorded version to compare.
8. **Who owns SH1?** It changes how the live bar starts. Recommendation: the omarchy division, with the owner's approval before the first switch, since a failed launcher change leaves the desktop without a bar.

## Verify this plan

- `agent-practice-sprawl plan-lint` passes for this file once the grant row is in `~/.local/state/agent-ops/sprawl-approvals.json` and agent-ops exports `AGENT_PRACTICE_SPRAWL_APPROVAL_CONTEXT` with the scope line above.
- `agent-practice-docs check --strict` and `just ci` pass in this worktree.

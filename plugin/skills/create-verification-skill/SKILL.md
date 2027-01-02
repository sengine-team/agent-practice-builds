---
name: create-verification-skill
description: Use when a repository needs a new project-local Layer 3 runtime verification skill (.agents/skills/verify-app/SKILL.md) and an initial docs/features/ map covering human- and LLM-driven surfaces. Not for periodic verify-app upkeep (use maintain-verification-skill) or backfilling all shipped features (use migrate-features).
---

# Create a project verification skill

Build the repository's canonical Layer 3 live verification skill at `.agents/skills/verify-app/SKILL.md` and seed `docs/features/`. This skill drives the real running app, CLI, MCP server, or service — it complements (and does not replace) `agent-verify` Stop-hook static checks.

## 1. Interview the repository

Inspect entrypoints, tests, scripts, and configs to answer five questions across both **human-driven** (`ui`, `tui`, `cli`) and **LLM-driven** (`cli`, `mcp`, `api`, `ipc`, `library`) surfaces:

1. **Surface:** What external capabilities can a human or an LLM operate? List every surface (UI routes, desktop windows, interactive or `--json` CLIs, MCP tools, HTTP/IPC endpoints).
2. **Run:** How do you build and launch the real artifact locally?
3. **Drive:** How do you send real inputs to each surface (Playwright, `gui-sandbox`, CLI invocations, MCP tool calls, HTTP requests)?
4. **Observe:** What concrete output, exit code, DOM/UI state, screenshot, or persisted file proves the behavior worked?
5. **Isolate:** How do you use disposable data, scratch directories, or ephemeral ports to protect real user state? How does the installed copy go live? Which isolated runtime tests the real installer? Use gui-sandbox with a scratch HOME for Omarchy plugins and host config, or rootless Podman with systemd for user units and CLIs. Use both flows for an installer that ships a plugin and units.

## 2. Write `.agents/skills/verify-app/SKILL.md`

Create `.agents/skills/verify-app/SKILL.md` with these fixed sections so any host (Claude, Codex, Grok, Antigravity) can read and run it directly:

- **Launch:** Exact build/start commands, environment variables, and isolated scratch paths.
- **Doctor:** Fast prerequisite checks (binaries, ports, fixtures, and `agent-practice-docs` version supporting `kind: feature`).
- **Drive:** How to execute verification against sub-feature IDs in `docs/features/*.md`. The feature docs own external inputs and expected outcomes; `verify-app` owns launch, isolation, and driver mechanics and refers to `feat.<id>` entries. Wire a `just verify-features` recipe calling installed `verify-features` (and optionally `just feature-drift` calling `feature-drift`) so deterministic shell proof blocks run without an LLM copy-pasting commands.
- **Evidence:** Where proof logs, screenshots, or command transcripts are written and what constitutes `Pass`, `Fail`, or `Unrun (<reason>)`. For live surfaces, use `verification-receipt record` and cite the receipt paths for the stages that ran.
- **Live install:** Name the explicit install command, the isolated-install recipe (`just verify-install`), and the read-only live capture command. Name the receipt stages `sandbox-install`, `live-install`, and `live-capture`. Run the explicit install only after its isolated-install receipt passes and the live step is approved. Mark this section as inapplicable for repos without a live surface. [Install verification recipes](../agent-practice-builds/references/recipes.md#verify-an-installed-copy-just-verify-install)
- **Cleanup:** Exact teardown commands (stop daemons/sandboxes, remove temp dirs) that preserve the evidence summary.
- **Helpers:** Reusable wrapper scripts or fixture generators if needed. Prefer the installed `verify-features` and `feature-drift` CLIs on `PATH` (installed by `agent-practice-builds`'s `./install.sh` or `just install-cpu-gate`). Only vendor a local copy of `verify_features.py` + `feature_proofs/` when a standalone repo must run without `agent-practice-builds` installed.
- **Feature-to-Source Map:** A short table mapping each `docs/features/<slug>.md` to the source paths that implement it so `maintain-verification-skill` checks only features whose mapped files changed since `last_verified`.

For changed features, the same Drive and Evidence instructions should let an expert replay
the affected journey and save its screenshots, transcripts, or other runtime outputs.
Keep the [expert review](../local-code-review/references/runtime-expert-review.md) outside deterministic CI.
Mark its walkthroughs as judgment checks in the feature docs.

For applicable performance-sensitive paths, document the deterministic `just test-perf` gate separately from live runtime verification. Record fixture seeds and scales, expected work counts, memory bounds, runtime and tool versions, commands and evidence. Explain each inapplicable metric and its substitute. Identify daemon and native allocation diagnostics separately from deterministic assertions, and mark a gate not yet implemented as unrun rather than passed. Follow `performance-budgets` (in `agent-practice-perf`) for the pilot and CI wiring.

## 3. Seed `docs/features/`

1. Create `docs/features/README.md` (`kind: process`, `status: active`) linking every feature file with its `actors` (`human`, `llm`), `surfaces` (`ui`, `tui`, `cli`, `mcp`, `api`, `ipc`, `library`, `skill`, `hook`), and an explicit **Coverage** section (`partial — seeded; unmapped surfaces: ...` or `complete`). Link `docs/features/README.md` from root `README.md` when appropriate.
2. Scaffold 3–5 core feature docs (`agent-practice-docs new feature <slug>`) as 30–60 line undated files (`docs/features/<slug>.md`) with the four required H2s:
   - `## Sub-features` (stable slug-independent IDs `feat.<id>` with actor/surface tags)
   - `## How to get to it` (UI route, CLI subcommand, MCP tool, API endpoint, and any human↔LLM continuation point)
   - `## Driving it` (concrete external inputs and observable outcomes; zero internal module/function narration). Tag deterministic shell proofs with `` ```sh verify feat.<id> `` (or `<!-- verify: feat.<id> -->` above a `sh`/`bash` fence); each block runs in an isolated scratch directory with `REPO_ROOT`, `SCRATCH_DIR`, `EVIDENCE_DIR`, and `TMPDIR` exported. Mark interactive UI, host-registration, destructive, or LLM-evaluation steps explicitly as manual or judgment (` ```sh manual feat.<id> <reason> `, ` ```text judgment feat.<id> <reason> `, or `<!-- manual: feat.<id> <reason> -->` / `<!-- judgment: feat.<id> <reason> -->`) so automated runs and `maintain-verification-skill` execute deterministic proofs directly and report manual/judgment items separately without running them.
   - `## Gotchas` (preconditions, idempotency, locks, non-obvious flags, operator traps)
3. Before collecting install receipts, add `install_kind` and `source_paths` to feature doc frontmatter for each live surface. Set `install_kind` to `omarchy-plugin`, `systemd-user`, `host-config`, or `cli`. List the files that affect the installed surface, including its installer, as repo-relative globs in `source_paths`. Use the feature filename stem as the receipt's surface name.
4. For an existing repository with broader shipped behavior, run `migrate-features` next to backfill the remaining surfaces.

## 4. Prove end-to-end once

1. Run **Doctor** and **Launch** from `.agents/skills/verify-app/SKILL.md`, and run `just verify-features --strict-coverage` (or `verify-features --list`) to confirm every `feat.<id>` is either an automated proof or an explicit manual/judgment entry, plus `feature-drift .` if the repo exposes a CLI or `justfile`.
2. Drive at least one seeded feature in the running build and record its `Pass` evidence. For a live surface, run `just verify-install` and record its receipt before any approved live install.
3. Run **Cleanup** and confirm the recorded evidence survives teardown.
4. Run `agent-practice-docs reindex && agent-practice-docs check --strict` and `just check`.

---
name: local-code-review
description: Use when running a local pre-PR code review after deterministic checks pass, choosing or escalating a review tier (fast, standard, deep, or opt-in frontier), reviewing a branch with full repository context before opening or updating a pull request, or running an incremental fix-and-re-review loop until HEAD is clean.
---

# Local code review

For changed public symbols, try `agent-ops codegraph explore "SYMBOL"` to find affected callers. Verify them in source. Use `rg` if the index is absent or stale. Keep review read-only.

Run a repository-aware, high-precision code review locally after deterministic checks (formatters, linters, typecheckers, and tests) pass and before opening or updating a pull request. A clean review is one verification layer, not a substitute for tests or human approval.

## 1. Prerequisites and deterministic harness setup

1. Confirm the repository's deterministic checks have already passed on the current code (for example `just check`, `./test/all`, or the repo's documented test and lint commands). Do not waste review passes on formatting, syntax, or type errors that tools already catch.
2. Run `scripts/review_harness.py prepare` to deterministically compute `<base>`, `<merge-base>`, `HEAD`, diff stats, automatic tier selection (`fast` / `standard` / `deep`), base-branch pinned rules and provenance hashes, and the next HEAD state-machine action:

   ```sh
   python3 -B scripts/review_harness.py prepare --base <base> --json
   ```

   Pass `--include-rule-text` when dispatching read-only finder prompts that need the pinned base-branch rules inline, `--tier <fast|standard|deep|frontier>` to override auto-selection (`frontier` is opt-in only), or `--full` to force a fresh round 1.
3. Confirm whether you are reviewing committed branch changes (`<merge-base>...HEAD`) or also uncommitted edits (`dirty` in the harness output). For a pre-PR pass, prefer reviewing committed `HEAD` so the verdict binds to a specific commit SHA.

## 2. Review tiers and progressive escalation

Start cheap to knock out low-hanging fruit, then expand depth and model strength once the lower tier is clean. The caller (or a base-branch `REVIEW.md`) can choose a starting tier or target ladder; if none is specified, default to `standard` (or start at `fast` when iterating on a large or early branch).

| Tier | Goal | Scope & passes | Model selection |
| --- | --- | --- | --- |
| `fast` | Sweep low-hanging bugs, broken callers, and obvious rule violations cheaply | Diff + direct callers; 1 focused finder pass + filter pass | Fast/economical model (for example `sonnet`, `terra`, `hydrogen`, `flash`, or the host's fast subagent tier) |
| `standard` | Default pre-PR review | Full repo context (callers, configs, companion surfaces, recent `git log`); 2–4 focused finder passes + independent verification/filter pass | Primary coding model |
| `deep` | High-risk changes, subtle invariants, security/concurrency, or final sign-off | Full repo context + cross-module invariants and history; multi-angle finders + independent verification/filter pass | Strongest reasoning model (for example `fable`/`opus` on Claude, `gpt-6.2-astra` on Codex, `pro`/top tier on Google/Grok) and/or parallel finders across 2+ model families |
| `frontier` *(opt-in only)* | Unusually confusing logic, subtle concurrency/state-machine edge cases, or hard-to-reason-about changes | Same full-repo + cross-module scope as `deep`, run at elevated reasoning effort across 2+ model families | Top models with elevated reasoning effort (`--effort xhigh`/`max` on `agy`/`claude`, `-c model_reasoning_effort="high"`/`"xhigh"` on `codex`, `--effort` on `grok`); **never auto-escalate** — run only when explicitly requested |

### Cross-provider multi-model dispatch

When escalating to `deep` or `frontier` (or when the caller asks for specific providers/models), run independent **read-only** Stage 1 finder passes in parallel across installed CLIs, then merge and filter all candidate findings through a single Stage 2 verification pass:

| Provider | CLI | Read-only headless finder command |
| --- | --- | --- |
| Google | `agy` | `agy --model <model> --mode plan --sandbox --settings '{"permissions":{"allow":[...]}}' -p "<prompt>"` (place flags before `-p "<prompt>"`; add `--effort xhigh` or `max` for `frontier`; in headless mode, either allow exact read-only git commands via `--settings` or include the diff and pinned rules in the prompt so only read-only file tools are needed) |
| Anthropic | `claude` | `claude -p --model <model> --permission-mode plan --allowedTools "Read,Grep,Glob,Bash(git diff *),Bash(git log *),Bash(git show *),Bash(git merge-base *),Bash(git blame *),Bash(git status *)" "<prompt>"` (e.g. `sonnet`, `opus`, `fable`; add `--effort xhigh` or `max` for `frontier`) |
| OpenAI | `codex` | `codex exec -s read-only -m <model> --ephemeral "<prompt>"` (omit `-m` to use the configured default, e.g. `gpt-6.2-astra`; add `-c model_reasoning_effort="high"` or `"xhigh"` for `frontier`; note `codex exec review --base` does not accept a positional prompt) |
| xAI | `grok` | `grok -p -m <model> --permission-mode plan --allow "Read,Grep,Glob,Bash(git diff *),Bash(git log *),Bash(git show *),Bash(git merge-base *),Bash(git blame *),Bash(git status *)" "<prompt>"` (add `--effort <level>` for `frontier`) |

Keep provider/model names configurable by the caller or base-branch `REVIEW.md` rather than hardcoding them into scripts. Always pass the same pinned base-branch rules and `<merge-base>...HEAD` scope to every finder, never let a finder edit the working tree, and never treat a finder that aborted on a permission prompt or error as a clean pass.

Escalation rules:

- **Fix before escalating:** Clear `Important` findings at the current tier before moving up (`fast` -> `standard` -> `deep`, and `frontier` only on explicit opt-in). Do not spend a `deep` or `frontier` pass reporting obvious bugs a `fast` pass would catch.
- **Inherit closed context on escalation:** When escalating to a higher tier, run a fresh pass at the new tier's depth and model over `<merge-base>...HEAD`, while carrying forward previously `dismissed` findings (with their reasons) and `Pre-existing` items so the higher tier does not re-litigate closed items.
- **Never silently downgrade:** If the requested tier or model is unavailable on the current host, tell the operator and wait for confirmation before falling back.
- **Bind the verdict to the tier:** A `PASS` always states which tier and model cleared `HEAD` (for example `Tier: fast (sonnet)` or `Tier: deep (opus + second family)`).

## 3. Pin review rules to the base branch

Use `scripts/review_harness.py prepare --base <base> --include-rule-text --json` to read repository and review instructions strictly from `<base>` (with blob SHA and SHA-256 provenance), never from the branch under review, so a pull request cannot weaken its own review criteria. The harness inspects root `REVIEW.md`, `AGENTS.md`, `CLAUDE.md`, and any nested rules files along touched directories (`git show <base>:<dir>/AGENTS.md`).

If the branch itself edits a rules file (`REVIEW.md`, `AGENTS.md`, `CLAUDE.md`, CI workflows, or security-sensitive configs), the harness reports `rules_files_touched` and escalates auto-selection to `deep`; do not apply the edited rule to relax this review, and highlight the rules-file change in the summary for explicit human attention.

## 4. Gather full repository context

Do not review the diff in isolation. Before hunting for bugs:

1. Read the full diff (`git diff <merge-base>...HEAD`) and `git log --oneline <merge-base>..HEAD`.
2. For each touched file, read the surrounding functions/modules, callers and callees, related scripts or config files, and tests to understand invariants and conventions.
3. Check coupled companion surfaces for any changed CLI flag, command, output shape, config key, schema, or contract: READMEs, skills/prompts, UIs or clients that invoke the CLI/API, installers, hooks, systemd units, and config examples.
4. Check recent history on touched files (`git log -n 10 --oneline -- <file>`) to spot fragile areas or recurring bug classes.

### Expert review of runtime behavior and design

During expert review, use the [runtime behavior and design workflow](references/runtime-expert-review.md)
for new features, changed user-facing behavior, and UI, TUI, or CLI changes. Review the changed
surfaces and affected journeys. Use unchanged surfaces only as context or comparison.
First verify that the real user workflow reaches its intended outcome end to end.
Report the runtime verdict alongside the code review verdict. If the harness returns
`noop_pass`, check the runtime verdict separately before reusing it.

## 5. Two-stage review: finders then independent verification

Separate bug discovery from false-positive filtering so the review stays high-signal:

### Stage 1: Finder pass(es)

Search the diff and its surrounding repository context for concrete defects. When your host supports subagents, run 2–4 independent read-only finder passes in parallel (or run distinct focused passes sequentially in a single session):

- **Correctness and callers:** logic errors, off-by-one/boundary bugs, broken assumptions at call sites, state or lifecycle mismatches, race conditions, and error-handling gaps.
- **Data integrity:** a check and a later write with an await, a lock release, or another query between them; a read-modify-write that drops fields it does not know; an outbound call with no deadline; a queue with no bound.
- **Rules, security, and config:** violations of pinned base-branch rules, unsafe shell/path/permission handling, secret or PII leaks, backward-incompatible schema/config changes.
- **Behavioral regressions and missing coverage:** edge cases where changed behavior diverges from documented contracts or lacks assertions.
- **Parity and ripple (companion updates):** surfaces that now disagree with the diff or missed a companion update — documentation, READMEs, skills/prompts, UIs or clients calling changed CLI flags/outputs/APIs, installers, hooks, systemd units, schemas, config examples, and sibling consumers. Flag concrete contract mismatches (such as a UI calling a renamed/removed flag or docs advertising stale defaults) as `Important`; flag minor wording drift as `Nit`.

### Stage 2: Verification and filter pass

Independently verify every candidate finding against the actual source files (not just the diff hunk):

- **Drop false positives:** discard any finding prevented by callers, guards, types, or invariants elsewhere in the repository.
- **Drop linter and style noise:** discard formatting, naming, import order, or mechanical style comments already covered by linters, formatters, or typecheckers.
- **Deduplicate and ground:** merge overlapping findings and require an exact `file:line` citation plus a concrete failure scenario for every surviving item. Drop any claim you cannot verify in the source.
- **Check provenance:** use `git blame` or `git show <merge-base>:<file>` to verify whether a bug was introduced by this branch or already existed before `<merge-base>`.

## 6. Severity taxonomy and verdict

Tag every surviving finding with one of three labels and a `file:line` citation:

- **`Important` (blocking):** A real bug, behavioral regression, security/data-loss risk, or pinned-rule violation introduced by this branch. A bug fix that changes behavior and has no new or updated test that fails before the fix and passes after it is also `Important`. Must be fixed—or explicitly dismissed with a written reason—before the review passes.
- **`Nit` (non-blocking):** A minor clarity or maintainability improvement. Worth considering, never blocks the PR.
- **`Pre-existing` (non-blocking):** A real bug already present at `<merge-base>` that this branch did not introduce. Record it for awareness without blaming or blocking the author.

End every review with an explicit summary and verdict bound to the commit SHA:

- `Reviewed SHA:` full `HEAD` SHA
- `Tier:` `<fast|standard|deep|frontier>` (`<model(s)>`)
- `Round:` `<N> of 3` (within current tier)
- `Cleared tiers:` list of tiers passed on `HEAD` (or `none`)
- `Counts:` `Important: <n>`, `Nit: <n>`, `Pre-existing: <n>`
- `Verdict:` `PASS` only when `HEAD` equals `Reviewed SHA` and open `Important` count is `0`; otherwise `BLOCKED`. Never treat a missing or interrupted verdict as a pass.

## 7. Bounded incremental re-review loop

Drive the state machine with `scripts/review_harness.py`, which persists review state **outside the tracked repository tree** at `$(git rev-parse --git-path local-code-review/<branch-slug>.json)` (working in both primary clones and linked worktrees; override with `--state-file` if needed).

After each review round, record the verdict, findings, resolutions, and dismissals so the state file and HEAD verdict stay deterministic:

```sh
python3 -B scripts/review_harness.py record --base <base> --tier <tier> --model "<model(s)>" \
  --findings-json findings.json --resolve <fixed-id> --dismiss "<id>=<technical reason>"
python3 -B scripts/review_harness.py status --json
```

Use `scripts/review_harness.py reset` to clear branch state when starting over manually. The harness stores:

- `base_ref`, `merge_base`, and `reviewed_sha` (full `HEAD` SHA)
- `tier` (`fast`, `standard`, `deep`, or `frontier`), `model` (model identifier(s) used), and `cleared_tiers` (list of `{tier, model, sha}` records)
- `round` (integer starting at `1` for the current tier)
- `findings`: list of `{id, severity, location, summary, status, reason, found_in_tier}` where `status` is `open`, `resolved`, or `dismissed`

When rerunning after fixes or escalating, follow the `action` emitted by `scripts/review_harness.py prepare`:

1. **`full_review`:** Triggered by `--full`, missing prior state, a changed `base_ref`/`merge_base`, or a rebased/rewritten branch (`reviewed_sha` is not an ancestor of `HEAD`). Run a fresh round 1 over `<merge-base>...HEAD`.
2. **`noop_pass`:** `HEAD` matches `reviewed_sha`, `base_ref` and `merge_base` match, the requested `tier` is already in `cleared_tiers` for `HEAD`, and open `Important` count is `0`. Report `PASS` immediately without re-reviewing.
3. **`escalate`:** Requested `tier` is higher than the last reviewed `tier` (`fast` -> `standard` -> `deep`, or opt-in `deep` -> `frontier`). Reset `round` to `1` and review `<merge-base>...HEAD` at the higher tier while preserving `carried_findings` (`dismissed` and `Pre-existing` items).
4. **`incremental` (same-tier rerun):** Inspect each previously `open` `Important` finding against the current tree (`--resolve` or `--dismiss "<id>=<reason>"`), then run the two-stage pass over the harness's `diff_range` (`<reviewed_sha>..HEAD`) plus any newly touched callers or files. Do not re-flag already dismissed findings or old `Nit` / `Pre-existing` items.
5. **`human_escalation` (round cap):** The harness caps automated fix-and-re-review loops at **3 rounds per tier**. When `Important` findings remain open after round 3, stop looping and present the remaining open items to a human for decision.

---
kind: guide
status: active
last_verified: 2026-12-01
---

# Use Agent Practice Builds with another agent

Copy the block below into the project instructions your agent loads. If it
only accepts session instructions, paste the block at the start of the
session. The block gives the agent the core workflow. It is self-contained
and requires no plugin.

If your agent can load skill files directly, you
can also make the [skill file](../plugin/skills/agent-practice-builds/SKILL.md)
available through its documented skill mechanism.

```markdown
## Build and test with just

- Read the repository's justfile before running build, test, install, or
  cleanup commands. Use its documented recipes. If it maps pytest to a
  recipe with `# agent-practice-builds: pytest`, use that recipe for focused
  pytest runs and pass each argument separately. Keep a quoted selector such
  as `'one or two'` together.
- When handing work to an implementer, list the checks this repository
  requires, where to run them, and what counts as a pass. Include Agent Practice
  Docs or Agent Practice Sprawl when the project uses them. After running the
  checks, record their results and identify any that still need to run.
- When asked to adopt just, trace the commands contributors and CI already
  use. Preserve the native tools, working directory, arguments, environment,
  exit status, and output paths. Add recipes for operations the project
  supports. Use `just check` for full verification, `just test` for tests,
  `just build` for a usable artifact, and `just install` for installation.
  Verify each recipe in a fresh checkout.
- When asked to route disk-heavy work to scratch, use the project's
  configuration. For a new setup, let an ignored `.env.just` set
  `BUILD_SCRATCH_ROOT`. Keep portable defaults when it is unset. Report
  an actionable error if a configured root is unusable. Give each run a
  private directory and export `TMPDIR` before launching child processes.
  If pytest uses `--basetemp`, give it a unique child directory. Keep
  reusable compiler output separate by checkout and let each tool manage
  its own dependency caches.
- Document what `just clean` removes. On shared scratch, mark each project's
  run directories and hold a lock for the duration of each run. Remove only
  the project's marked, unlocked runs. Verify repeat cleanup, overlapping
  builds, and the resulting artifact. If scratch fills, check free bytes
  and inodes on the failing path.
```

These instructions tell the agent which recipe to choose, but they add no
automatic reminder. The reminder for direct pytest calls needs the plugin's
hook, which only the hosts in the [installation guide](install.md) load.
See the [quickstart](quickstart.md) for a worked example and the
[manual](manual.md) for the full setup.

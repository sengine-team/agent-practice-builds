---
name: kill-comments
description: Use when stripping comment slop from a diff, PR, or module, or enforcing a strict no-comments standard where narrating, restating, and changelog comments are deleted and only non-obvious why constraints survive.
---

# Kill comment slop

Code should explain *what* it does through clear names, types, and small functions. Strip every comment that does not carry information the code itself cannot express.

## 1. Classify every comment in scope

1. **Delete immediately:**
   - Narrating or step-by-step comments (`# validate input`, `# loop over items`, `# return result`).
   - Comments that restate types, parameter names, or obvious control flow.
   - Changelog or history comments (`# fixed #123`, `# added for feature X`, `# previously did Y` — that belongs in git log).
   - Hedging or apology comments (`# HACK`, `# probably fine`, `# might need refactor`).
   - Commented-out code and decorative section banners (`# === helpers ===`).
2. **Convert to executable code, then delete:**
   - An input precondition becomes a narrower type, a check that raises or returns an error, or a test. Never an `assert`. `assert` is removed under `python -O` and `NDEBUG`, so it is only for an internal invariant the caller cannot violate.
   - An internal invariant or ordering rule becomes an `assert`, a narrower type, a descriptive helper name, or a test, then the comment goes.
3. **Keep only (briefly):**
   - A declarative contract on a public API: the inputs it requires, and the effects it promises.
   - Non-obvious *why*: an external API quirk, protocol/spec citation, OS or hardware bug workaround, concurrency/lock ordering rule that types cannot enforce, or tool-parsed directives (`# agent-practice-builds: pytest`, `# noqa`, license headers, docstrings required by public API linters).

## 2. Verify zero behavior change

1. Run the repository gate (`just check`) and `agent-practice-sprawl` (if configured) to confirm zero test regressions and zero remaining comment smells (`narrating-comment`, `hedging-comment`, `changelog-comment`, `commented-out-code`).
2. Report how many comments were deleted, how many were converted into assertions/tests/types, and list any kept *why* comments.

---
name: investigate
description: Use when answering read-only codebase questions ("how does X work?", "why was Y built this way?", "where does Z happen?") with zero edits, direct file/line citations, and git-history archaeology. Not for making code changes or fixing bugs (use bug-fix or route-task).
---

# Investigate a codebase (read-only)

Answer "how" and "why" questions with verified evidence from code, docs, and git history. **Make zero edits** during an investigation.

## Playbook

1. **Scope the question:** Identify whether the user is asking *how* something works today, *why* a design choice was made, or *where* a behavior lives.
2. **Search docs and code in order:**
   - If the repo uses Agent Practice Docs, search with `agent_practice_docs_search` (or `agent-practice-docs search`) for ADRs and architecture docs first.
   - If available, use `agent-ops codegraph explore "SYMBOL"` to locate callers. Skip missing or stale indexes during read-only work. Never initialize or sync here.
   - Trace the real execution path in source files with `rg` and `read_file` — never guess from filenames or memory.
3. **Check git history for "why" questions:**
   - Run `git log -S <symbol> --oneline`, `git log -L <start>,<end>:<file>`, or `git blame` to find the commit message, ADR, or PR rationale behind surprising code.
4. **Present the answer cleanly:**
   - Lead with a 1–3 sentence direct answer.
   - Trace the exact path with clickable file/line links (`file:///absolute/path#L10-L20`).
   - Separate verified facts from inferences; if something is unclear or dead code, say so explicitly.
   - Add a small diagram (`explain-with-plantuml` or Mermaid) only when control flow or state transitions are genuinely clearer visually.

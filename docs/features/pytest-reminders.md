---
kind: feature
status: active
last_verified: 2026-12-11
actors: [human, llm]
surfaces: [hook]
source_paths:
  - plugin/hooks/remind.py
  - plugin/hooks/guidance.py
  - plugin/hooks/raw_commands.py
  - plugin/hooks/*.json
---

# Suggest the project's pytest recipe

## Agent Index

- **Kind:** feature
- **Status:** active
- **Read when:** Enabling the shell reminder or checking its reply.

## Sub-features

- `feat.pytest-reminder` (`llm` / `hook`) Receive a recipe suggestion with the original pytest arguments.
- `feat.pytest-opt-out` (`human` / `hook`) Remove the marker to silence the reminder.

## How to get to it

In the shell call's working directory, put `# agent-practice-builds: pytest`
above a justfile recipe with one variadic parameter, such as `verify-tests *args:`.
The installed host passes shell calls to the hook.

## Driving it

With that marker, submit `pytest -k smoke -v`. The advice ends with `just verify-tests -k smoke -v`.
The agent decides whether to run the suggested command.
Remove the marker and repeat the same call. A Codex event now produces empty stdout.

```sh verify feat.pytest-reminder feat.pytest-opt-out
mkdir "$SCRATCH_DIR/project"
export PLUGIN_DATA="$SCRATCH_DIR/plugin-data"
cd "$SCRATCH_DIR/project"
cat > justfile <<'EOF'
# agent-practice-builds: pytest
verify-tests *args:
    pytest {{args}}
EOF
printf '%s\n' '{"tool_input":{"cmd":"pytest -k smoke -v"}}' > event.json
python3 -I "$REPO_ROOT/plugin/hooks/remind.py" < event.json > "$EVIDENCE_DIR/marked.json"
python3 -c 'import json, sys; r=json.load(open(sys.argv[1])); assert r["hookSpecificOutput"]["additionalContext"].endswith("just verify-tests -k smoke -v")' "$EVIDENCE_DIR/marked.json"
sed '1d' justfile > unmarked
mv unmarked justfile
python3 -I "$REPO_ROOT/plugin/hooks/remind.py" < event.json > "$EVIDENCE_DIR/unmarked.out"
test ! -s "$EVIDENCE_DIR/unmarked.out"
```

**Pass, 2026-12-11.** The marked Codex event returned the expected suggestion. The same event produced zero bytes after marker removal.

## Gotchas

Two matching recipes make the choice ambiguous and suppress the suggestion.
Help flags and compound shell commands also suppress it.
Antigravity delivers queued advice on the next model call in the same conversation.

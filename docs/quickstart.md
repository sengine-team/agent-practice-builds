---
kind: guide
status: active
last_verified: 2026-12-01
---

# Try Agent Practice Builds in a small project

This walkthrough takes a tiny Python project from a bare pytest command to `just` recipes, an agent reminder and scratch cleanup. It takes about ten minutes. Each step shows the command and the output you should see. The output below comes from a real run on Linux with just 1.59.0, Python 3.14 and pytest 9.2.0. Your paths and timings will differ.

You need `just`, `python3` and an installed plugin. See [installation](install.md) for all three. The commands assume a POSIX shell on Linux, macOS or WSL; on native Windows, run the walkthrough inside WSL. The scratch step needs Linux.

## Make a practice project

Create a disposable project with three tests and a virtual environment that has pytest. Keep this shell open for the later steps.

```sh
mkdir -p /tmp/builds-demo/tests && cd /tmp/builds-demo
python3 -m venv .venv && . .venv/bin/activate && pip install -q pytest
cat > tests/test_math.py <<'EOF'
def test_one():
    assert 1 + 1 == 2

def test_two():
    assert 2 * 2 == 4

def test_other():
    assert 3 - 1 == 2
EOF
python3 -m pytest -q
```

The last command is the project's existing test command. It should report `3 passed`. The recipes below call `python3` from the activated environment, so start your agent from this same shell.

## Ask an agent to find the project's checks

Open the project in a fresh agent session and ask:

> Use Agent Practice Builds to find the checks this project runs. Show me how to run one focused test and how to verify the whole change.

The agent loads the `agent-practice-builds` skill. In this project it finds no justfile, CI file or contributor docs, so it should report the native command `python3 -m pytest`, run from the project root. It should also say that the project has no declared full gate. In your own project, the agent lists each check with its working directory, environment and source file, and marks missing ones as absent.

## Wrap the existing command in a just recipe

Ask the agent to wrap the command in a recipe, or create the justfile yourself:

```sh
cat > justfile <<'EOF'
set shell := ["sh", "-eu", "-c"]
set positional-arguments

default:
    @just --list --unsorted

test *args:
    python3 -m pytest "$@"

check: test
EOF
just
```

Bare `just` runs the first recipe, which lists the others and changes nothing:

```text
Available recipes:
    default
    test *args
    check
```

The recipe keeps the existing command. `set positional-arguments` and `"$@"` pass each argument to pytest unchanged, so a quoted selector with spaces stays one argument.

## Run one focused test and the full gate

Run a focused selection while you work:

```sh
just test -k 'one or two' -v
```

```text
python3 -m pytest "$@"
============================= test session starts ==============================
platform linux -- Python 3.14.8, pytest-9.2.0, pluggy-1.7.0 -- /tmp/builds-demo/.venv/bin/python3
cachedir: .pytest_cache
rootdir: /tmp/builds-demo
collecting ... collected 3 items / 1 deselected / 2 selected

tests/test_math.py::test_one PASSED                                      [ 50%]
tests/test_math.py::test_two PASSED                                      [100%]

======================= 2 passed, 1 deselected in 0.01s ========================
```

Then run the full gate before you call the change done:

```sh
just check
```

The output should end with `3 passed`. A focused run helps you find a problem, but only the full gate verifies the change.

## Annotate the pytest recipe to get reminders

Add the marker comment directly above the test recipe. Leave the recipe body unchanged.

```just
# agent-practice-builds: pytest
test *args:
    python3 -m pytest "$@"
```

Now, when an agent runs a plain pytest command from this directory, the plugin's hook suggests the recipe. To test this without an agent, send the hook the event a host would send. Replace `<checkout>` with the path to your Agent Practice Builds clone:

```sh
echo '{"tool_input":{"command":"pytest -k '"'"'one or two'"'"' -v"}}' |
    python3 -I <checkout>/plugin/hooks/remind.py
```

```text
{"hookSpecificOutput": {"hookEventName": "PreToolUse", "additionalContext": "Use the project's scratch settings with just test -k 'one or two' -v"}}
```

Without the comment, the same command prints nothing. The hook also prints nothing for commands with shell syntax, such as `pytest | tee log`. The [manual](manual.md#point-agents-to-the-pytest-recipe) lists every case it skips.

Antigravity uses a different event shape and gets a different reply:

```sh
echo '{"toolCall":{"args":{"CommandLine":"pytest -k smoke","Cwd":"/tmp/builds-demo"}}}' |
    python3 -I <checkout>/plugin/hooks/remind.py
```

```text
{"decision": "allow", "reason": "Use the project's scratch settings with just test -k smoke"}
```

In a real agent session, the note appears beside the agent's pytest call. The agent decides whether to rerun with the recipe.

## Put temporary files on scratch and clean them up

This optional step sends each test run's temporary files to a scratch directory, then removes finished runs with `just clean`. It needs Linux with `flock`.

Copy the two scratch scripts, give the wrapper your project's name, and point an ignored `.env.just` at a scratch directory:

```sh
mkdir -p scripts /tmp/builds-scratch
cp <checkout>/scripts/with-build-scratch <checkout>/scripts/clean-build-scratch scripts/
sed -i 's/^project=agent-practice-builds$/project=demo/' scripts/with-build-scratch
echo 'BUILD_SCRATCH_ROOT=/tmp/builds-scratch' > .env.just
echo '/.env.just' >> .gitignore
```

Then update the justfile so it reads `.env.just`, runs tests through the wrapper and has a `clean` recipe:

```just
set shell := ["sh", "-eu", "-c"]
set positional-arguments
set dotenv-filename := ".env.just"

default:
    @just --list --unsorted

# agent-practice-builds: pytest
test *args:
    scripts/with-build-scratch python3 -m pytest "$@"

check: test

clean:
    scripts/clean-build-scratch demo
```

Run the tests, look at the scratch directory, then clean it:

```sh
just test -q
ls -A /tmp/builds-scratch
just clean
ls -A /tmp/builds-scratch
```

The test run leaves one private directory named after the project, such as `demo.gxpw2hkE`. Its `.build-scratch-project` marker contains `demo`. `just clean` prints its command and exits 0, and the second `ls` prints nothing. Running `just clean` again is safe and also exits 0.

A configured but missing directory stops the run with a clear error instead of silently using the default location. A shell variable overrides `.env.just`, so you can try this directly:

```sh
BUILD_SCRATCH_ROOT=/tmp/builds-missing just test -q
```

```text
scripts/with-build-scratch python3 -m pytest "$@"
build scratch: BUILD_SCRATCH_ROOT is not an accessible directory: /tmp/builds-missing
error: recipe `test` failed on line 10 with exit code 1
```

To turn scratch off, see the [manual](manual.md#put-temporary-build-files-on-a-scratch-disk). When you are finished, delete `/tmp/builds-demo` and `/tmp/builds-scratch`.

## Apply this to your own project

Ask the agent the same question in your own project. Then follow the [manual](manual.md) to wrap each existing command, hand verification to an implementer and set up scratch storage safely. The [recipe examples](../plugin/skills/agent-practice-builds/references/recipes.md) cover Python with uv, Node, Rust, CMake, shell and mixed repositories.

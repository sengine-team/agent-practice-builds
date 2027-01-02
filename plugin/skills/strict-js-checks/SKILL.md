---
name: strict-js-checks
description: Use when configuring or auditing standalone vanilla JavaScript checks (oxlint, node --check, tsc --allowJs --checkJs --noEmit, HTML script extraction) and justfile recipes. Not for day-to-day JS edits (use writing-js) or TypeScript projects (use strict-typescript-checks).
---

# Strict JavaScript checks

Check standalone vanilla JavaScript files and inline scripts in HTML. Load `setup-strict-checks` first for the shared justfile conventions.

## Boundary with TypeScript

Use this skill when the repository has JavaScript and no TypeScript toolchain: no `tsconfig.json`, and no tracked `.ts`, `.tsx`, `.mts`, or `.cts` files.

Use `strict-typescript-checks` when any of those TypeScript files or configs exist. That skill already covers `.js` and `.mjs` with ESLint and `tsc`. Do not run both skills on the same files.

Qt or QML helper scripts that are plain JavaScript and have no TypeScript config belong here. If those scripts sit next to TypeScript, keep them on `strict-typescript-checks`.

## Tools and versions

| Check | Tool | What it catches |
| --- | --- | --- |
| Syntax | `node --check` | Parse errors |
| Lint | `oxlint` | `eqeqeq`, unreachable code, unused bindings |
| Types | `tsc --allowJs --checkJs --noEmit` | JSDoc and inferred type errors |
| HTML scripts | extract `<script>` bodies, then the three checks above | Inline script defects that file globs miss |

Pin `oxlint` and `typescript` with the project's lockfile. Node comes from the project's runtime. These recipes were checked with oxlint 1.97.0 and TypeScript 7.0.2.

`oxlint -D eqeqeq` fails on `==`. `--deny-warnings` makes warnings fail. `--max-warnings 0` does the same. Default oxlint categories do not enable `eqeqeq`; deny it explicitly.

`tsc --allowJs --checkJs --noEmit --strict` typechecks JavaScript. A comparison of a number with a string fails with TS2367.

## Configuration

Create `.oxlintrc.json`:

```json
{
  "rules": {
    "eqeqeq": "error",
    "no-undef": "error",
    "no-unused-vars": "error"
  }
}
```

Create `jsconfig.json` for `checkJs`. Do not add `tsconfig.json` here; that file belongs to `strict-typescript-checks`.

```json
{
  "compilerOptions": {
    "allowJs": true,
    "checkJs": true,
    "noEmit": true,
    "strict": true,
    "noUncheckedIndexedAccess": true,
    "maxNodeModuleJsDepth": 0
  },
  "include": ["src/**/*.js", "tests/**/*.js"]
}
```

A repository that later adds TypeScript moves to `strict-typescript-checks` and drops these JavaScript-only recipes.

## Existing repositories

1. Run `node --check`, `oxlint`, and `tsc --allowJs --checkJs --noEmit` once and count findings.
2. Replace `==` with `===`, declare missing globals, and fix type errors rather than turning `checkJs` off.
3. Extract inline HTML scripts before deciding the JavaScript tree is clean.

## justfile recipes

List tracked `.js`, `.mjs`, and `.cjs` files with `git ls-files`. Fail when there are none. Fail with an install message when a tool is missing. HTML extraction writes only to a temporary directory.

```just
lint-js: syntax-js lint-js-oxlint lint-js-html
typecheck-js: typecheck-js-tsc

syntax-js:
    #!/bin/sh
    set -euf
    command -v node >/dev/null || { echo "install node" >&2; exit 1; }
    IFS='
    '
    set -- $(git -c core.quotepath=off ls-files -- '*.js' '*.mjs' '*.cjs')
    [ "$#" -gt 0 ] || { echo "syntax-js: no tracked JavaScript files" >&2; exit 1; }
    for f in "$@"; do node --check "$f"; done

lint-js-oxlint:
    #!/bin/sh
    set -euf
    command -v oxlint >/dev/null || { echo "install oxlint" >&2; exit 1; }
    IFS='
    '
    set -- $(git -c core.quotepath=off ls-files -- '*.js' '*.mjs' '*.cjs')
    [ "$#" -gt 0 ] || { echo "lint-js-oxlint: no tracked JavaScript files" >&2; exit 1; }
    oxlint --deny-warnings -D correctness -D suspicious -D eqeqeq "$@"

typecheck-js-tsc:
    #!/bin/sh
    set -euf
    command -v tsc >/dev/null || { echo "install typescript" >&2; exit 1; }
    git -c core.quotepath=off ls-files -- '*.js' '*.mjs' '*.cjs' | grep -q . || { echo "typecheck-js-tsc: no tracked JavaScript files" >&2; exit 1; }
    tsc --allowJs --checkJs --noEmit --strict --pretty false

lint-js-html:
    #!/bin/sh
    set -euf
    command -v python3 >/dev/null || { echo "install python3" >&2; exit 1; }
    command -v node >/dev/null || { echo "install node" >&2; exit 1; }
    command -v oxlint >/dev/null || { echo "install oxlint" >&2; exit 1; }
    git -c core.quotepath=off ls-files -- '*.html' '*.htm' '*.xhtml' > /dev/null
    html_list=$(git -c core.quotepath=off ls-files -- '*.html' '*.htm' '*.xhtml')
    [ -n "$html_list" ] || { echo "no tracked HTML files; skipping"; exit 0; }
    tmp=$(mktemp -d)
    trap 'rm -rf "$tmp"' EXIT
    git -c core.quotepath=off ls-files -z -- '*.html' '*.htm' '*.xhtml' > "$tmp/html.list"
    python3 - "$tmp" <<'PY'
import pathlib, sys
from html.parser import HTMLParser

out = pathlib.Path(sys.argv[1])
names = [n.decode() for n in (out / "html.list").read_bytes().split(b"\0") if n]

class Scripts(HTMLParser):
    def __init__(self, dest: pathlib.Path) -> None:
        super().__init__()
        self.dest = dest
        self.n = 0
        self.buf: list[str] | None = None

    def handle_starttag(self, tag, attrs):
        if tag != "script":
            return
        attrs = dict(attrs)
        if attrs.get("src"):
            return
        self.buf = []

    def handle_data(self, data):
        if self.buf is not None:
            self.buf.append(data)

    def handle_endtag(self, tag):
        if tag != "script" or self.buf is None:
            return
        self.n += 1
        (self.dest / f"inline-{self.n}.js").write_text("".join(self.buf), encoding="utf-8")
        self.buf = None

for name in names:
    parser = Scripts(out)
    parser.feed(pathlib.Path(name).read_text(encoding="utf-8"))
    parser.close()
PY
    found=0
    for f in "$tmp"/inline-*.js; do
        [ -f "$f" ] || continue
        found=1
        node --check "$f"
        oxlint --deny-warnings -D correctness -D suspicious -D eqeqeq "$f"
    done
    [ "$found" -eq 1 ] || echo "no inline HTML scripts; skipping"
```

A JavaScript-only repository may compose these into bare `lint` and `typecheck`. The router shows how to compose suffixed recipes into `check`. Pair them with the project's existing test recipe.

## Verify the gate fails

1. Run `just lint-js typecheck-js` and confirm it exits 0.
2. Write `const x = ;` in a `.js` file. Confirm `just syntax-js` exits non-zero, then revert.
3. Write `x == 1`. Confirm `just lint-js-oxlint` reports `eqeqeq`, then revert.
4. Compare a number with a string. Confirm `just typecheck-js-tsc` reports TS2367, then revert.
5. Put `x == 1` in an inline HTML `<script>`. Confirm `just lint-js-html` fails, then revert.
6. Run `just lint-js-oxlint` with oxlint removed from `PATH` and confirm it prints `install oxlint` and fails.
7. Run the full gate and confirm it exits 0.

---
name: strict-html-checks
description: Use when checking HTML5, XHTML5, or EPUB content documents with xmllint, html-validate, lychee --offline --include-fragments, ast-grep, or optional vnu.
---

# Strict HTML checks

Check tracked HTML5 pages and XHTML5 or EPUB content documents. Load `setup-strict-checks` first for the shared justfile conventions.

## Tools and versions

| Check | Tool | What it catches |
| --- | --- | --- |
| HTML5 lint | `html-validate` | Missing `lang`, missing `alt`, invalid nesting, WCAG rules |
| XHTML5 / EPUB well-formedness | `xmllint --noout --nonet` | Unclosed tags, mismatched tags, namespace errors |
| Local links and fragments | `lychee --offline --include-fragments` | Broken relative links and missing `#id` targets |
| Structural rules | `ast-grep scan` | Project patterns such as a missing skip link |
| Optional HTML standard | `vnu` or `java -jar vnu.jar` | Nu Html Checker errors |

Pin `html-validate` with the project's lockfile. Pin `lychee` and `ast-grep` in `mise.toml`. `xmllint` comes from libxml2. Record the versions you verified.

`html-validate` searches only `.html` files unless `--ext` lists more. Pass `--ext=html,htm,xhtml`. `--max-warnings 0` makes a warning fail. `--preset recommended` is the default; keep it when you also pass `--rule`.

`xmllint` treats `.xhtml` as XML. Do not pass `--html`: that parser accepts mismatched tags and exits 0. `--nonet` blocks DTD fetches.

`lychee --offline` checks local files only. `--include-fragments` defaults to `anchor-only` and fails when `#id` is missing.

`vnu` needs Java 17 or later. Keep it optional until the first run is clean.

## Configuration

Create `.htmlvalidate.json`:

```json
{
  "extends": ["html-validate:recommended"]
}
```

Add `html-validate:document` for full pages. Add `html-validate:a11y` when accessibility rules should fail the gate. If Prettier formats the HTML, also extend `html-validate:prettier`.

For ast-grep, commit `sgconfig.yml` and a `rules/` directory. Give each rule `severity: error`. A missing `sgconfig.yml` means the repository has no structural HTML rules yet.

EPUB content documents are XHTML5. Check them with `xmllint`, not with the HTML parser. Keep `html-validate` for HTML5 pages and for XHTML that is also served as HTML.

## Existing repositories

1. Run each recipe once and count findings per tool.
2. Fix missing `lang`, missing `alt`, and broken fragments rather than turning rules off.
3. A remaining `html-validate-disable` comment names the rule and gives a reason.
4. For a large backlog, follow the router's baseline and ratchet section.

## justfile recipes

Each recipe lists tracked files with `git ls-files`, fails when a language recipe has no files, and fails with an install message when its tool is missing. Config-style emptiness applies only to optional `vnu` when the project has not adopted it.

```just
lint-html: lint-html-validate lint-html-xml lint-html-links lint-html-ast

lint-html-validate:
    #!/bin/sh
    set -euf
    command -v html-validate >/dev/null || { echo "install html-validate" >&2; exit 1; }
    IFS='
    '
    set -- $(git -c core.quotepath=off ls-files -- '*.html' '*.htm' '*.xhtml')
    [ "$#" -gt 0 ] || { echo "lint-html-validate: no tracked HTML files" >&2; exit 1; }
    html-validate --preset recommended --max-warnings 0 --ext=html,htm,xhtml "$@"

lint-html-xml:
    #!/bin/sh
    set -euf
    command -v xmllint >/dev/null || { echo "install xmllint" >&2; exit 1; }
    IFS='
    '
    set -- $(git -c core.quotepath=off ls-files -- '*.xhtml' '*.opf' '*.ncx')
    [ "$#" -gt 0 ] || { echo "lint-html-xml: no tracked XHTML or EPUB XML files" >&2; exit 1; }
    xmllint --noout --nonet "$@"

lint-html-links:
    #!/bin/sh
    set -euf
    command -v lychee >/dev/null || { echo "install lychee" >&2; exit 1; }
    IFS='
    '
    set -- $(git -c core.quotepath=off ls-files -- '*.html' '*.htm' '*.xhtml')
    [ "$#" -gt 0 ] || { echo "lint-html-links: no tracked HTML files" >&2; exit 1; }
    lychee --offline --include-fragments "$@"

lint-html-ast:
    #!/bin/sh
    set -euf
    command -v ast-grep >/dev/null || { echo "install ast-grep" >&2; exit 1; }
    test -f sgconfig.yml || { echo "lint-html-ast: add sgconfig.yml and rules/" >&2; exit 1; }
    ast-grep scan

# Optional. Keep out of the default lint until the first run is clean.
lint-html-vnu:
    #!/bin/sh
    set -euf
    IFS='
    '
    set -- $(git -c core.quotepath=off ls-files -- '*.html' '*.htm' '*.xhtml')
    [ "$#" -gt 0 ] || { echo "lint-html-vnu: no tracked HTML files" >&2; exit 1; }
    if command -v vnu >/dev/null; then
        vnu --errors-only --Werror "$@"
    elif command -v java >/dev/null && [ -f vnu.jar ]; then
        java -jar vnu.jar --errors-only --Werror "$@"
    else
        echo "install vnu or add vnu.jar and Java 17+" >&2
        exit 1
    fi
```

An HTML-only repository may name `lint-html` plain `lint`. The router shows how to compose suffixed recipes into `check`.

## Verify the gate fails

1. Run `just lint-html` and confirm it exits 0.
2. Remove `alt` from an `img`. Confirm `just lint-html-validate` reports `wcag/h37` and exits non-zero, then revert.
3. Leave a `<p>` unclosed in an `.xhtml` file. Confirm `just lint-html-xml` exits non-zero, then revert.
4. Point a link at `#missing`. Confirm `just lint-html-links` reports `Cannot find fragment`, then revert.
5. Run `just lint-html-validate` with `html-validate` removed from `PATH` and confirm it prints `install html-validate` and fails.
6. Run the full gate and confirm it exits 0.

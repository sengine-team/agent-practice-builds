---
name: strict-css-checks
description: Use when checking web, EPUB, or print CSS with Stylelint 18 or later, Biome, or an EPUB and print Stylelint profile.
---

# Strict CSS checks

Lint and format-check tracked CSS for the web, and apply a second profile for EPUB and print. Load `setup-strict-checks` first for the shared justfile conventions.

## Tools and versions

- Stylelint 18 or later is the CSS linter. Stylelint 18 needs Node.js 22.22.2, 24.15.0, or 26.0.0 and later. It dropped CommonJS-style short paths in `extends` and `plugins`; write full paths such as `stylelint-config-standard`.
- `stylelint-config-standard` is the web baseline. Stylelint 16 removed stylistic rules; format with Biome or another formatter.
- Biome formats CSS and runs a smaller CSS lint set. If the repository already has `biome.json`, keep Biome and tighten its CSS rules instead of adding a second formatter.
- EPUB and print CSS use a second Stylelint config. Do not lint those files with the web config alone.

Pin Stylelint, the standard config, and Biome with the project's lockfile. Run them through `npm ci` or the project's package manager.

Stylelint exits 2 on a lint problem, 78 on a bad config, and 64 on bad CLI usage. Pass `--max-warnings 0`. Do not pass `--allow-empty-input`: a glob that matches nothing must fail.

## Configuration

### Web: `stylelint.config.mjs`

```javascript
export default {
  extends: ["stylelint-config-standard"],
  rules: {
    "color-no-invalid-hex": true,
    "declaration-block-no-duplicate-properties": true,
    "selector-pseudo-class-no-unknown": true,
    "property-no-unknown": true,
  },
};
```

Stylelint 18 moved custom syntax into `languageOptions.syntax`. Put unknown properties there, not in `declaration-property-value-no-unknown` `propertiesSyntax`.

### EPUB and print: `stylelint.epub.config.mjs`

EPUB reading systems and print CSS reject or ignore several web patterns. Keep a second config:

```javascript
export default {
  extends: ["./stylelint.config.mjs"],
  rules: {
    "property-disallowed-list": ["position"],
    "unit-disallowed-list": ["vh", "vw", "dvh", "dvw"],
    "function-disallowed-list": ["calc"],
  },
};
```

Drop `calc` from the disallow list only after the target reading systems have been checked. Keep `position: fixed` and viewport units out of EPUB stylesheets. Print stylesheets may use physical units; keep those files on the EPUB/print recipe, not the web recipe.

### Biome

When `biome.json` exists, enable the CSS linter and formatter:

```json
{
  "css": {
    "formatter": { "enabled": true },
    "linter": { "enabled": true }
  }
}
```

`biome check` reports format and lint findings and does not write files. `biome format --write` stays out of the gate.

## Existing repositories

1. Run `stylelint --max-warnings 0` and, if present, `biome check` once and count findings.
2. Fix unknown properties, duplicate declarations, and invalid hex rather than disabling rules.
3. A remaining `stylelint-disable` comment names the rule and gives a reason.
4. Move EPUB and print files onto the second config before widening the web glob.

## justfile recipes

List tracked CSS with `git ls-files`. Fail when there are no CSS files. Fail with an install message when Stylelint or Biome is missing. Keep writing formatters out of the gate.

```just
lint-css: lint-css-web lint-css-epub lint-css-biome

format-check-css:
    #!/bin/sh
    set -euf
    command -v biome >/dev/null || { echo "install biome" >&2; exit 1; }
    IFS='
    '
    set -- $(git -c core.quotepath=off ls-files -- '*.css')
    [ "$#" -gt 0 ] || { echo "format-check-css: no tracked CSS files" >&2; exit 1; }
    biome format "$@"

lint-css-web:
    #!/bin/sh
    set -euf
    command -v stylelint >/dev/null || { echo "install stylelint" >&2; exit 1; }
    IFS='
    '
    set -- $(git -c core.quotepath=off ls-files -- '*.css' ':!:**/epub/**' ':!:**/print/**')
    [ "$#" -gt 0 ] || { echo "lint-css-web: no tracked web CSS files" >&2; exit 1; }
    stylelint --max-warnings 0 --config stylelint.config.mjs "$@"

lint-css-epub:
    #!/bin/sh
    set -euf
    command -v stylelint >/dev/null || { echo "install stylelint" >&2; exit 1; }
    IFS='
    '
    set -- $(git -c core.quotepath=off ls-files -- '**/epub/**/*.css' '**/print/**/*.css' '*.epub.css')
    [ "$#" -gt 0 ] || { echo "no EPUB or print CSS; skipping"; exit 0; }
    stylelint --max-warnings 0 --config stylelint.epub.config.mjs "$@"

lint-css-biome:
    #!/bin/sh
    set -euf
    test -f biome.json || { echo "no biome.json; skipping"; exit 0; }
    command -v biome >/dev/null || { echo "install biome" >&2; exit 1; }
    IFS='
    '
    set -- $(git -c core.quotepath=off ls-files -- '*.css')
    [ "$#" -gt 0 ] || { echo "lint-css-biome: no tracked CSS files" >&2; exit 1; }
    biome check --linter-enabled=true --formatter-enabled=false "$@"
```

If the repository has no Biome, drop `format-check-css` and `lint-css-biome`, and format with the project's existing CSS formatter in a check-only recipe. A CSS-only repository may compose these into bare `lint` and `format-check`. The router shows how to compose suffixed recipes into `check`.

If every stylesheet is EPUB or print, keep `lint-css-epub` and drop the web glob.

## Verify the gate fails

1. Run `just lint-css format-check-css` and confirm it exits 0.
2. Write `color: #gg0000;` in a web stylesheet. Confirm `just lint-css-web` exits non-zero, then revert.
3. Write `position: fixed;` in an EPUB stylesheet. Confirm `just lint-css-epub` exits non-zero, then revert.
4. Mis-indent a declaration. Confirm `just format-check-css` exits non-zero, then revert.
5. Run `just lint-css-web` with Stylelint removed from `PATH` and confirm it prints `install stylelint` and fails.
6. Run the full gate and confirm it exits 0.

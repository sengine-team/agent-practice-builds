---
name: strict-css-checks
description: Use when checking web-app or epub-standard-ebooks CSS with Stylelint 18 or later, Biome, or a profile that keeps low-specificity web rules off Standard Ebooks stylesheets.
---

# Strict CSS checks

Lint and format-check tracked CSS with the profile that matches the repository. Load `setup-strict-checks` first for the shared justfile conventions.

## Profiles

Pick one profile for the repository, or both when the tree has both kinds of stylesheet. Strict checks must follow the repository's intentional standard.

| Profile | Stylesheets | Specificity | Extra bans |
| --- | --- | --- | --- |
| `web-app` | HTML5 app and site CSS | Low: class selectors, no IDs, no qualifying types | `declaration-no-important` |
| `epub-standard-ebooks` | EPUB and print CSS | High contextual selectors are required, not a defect | `position`, viewport units, `calc` until reading systems are checked |

`web-app` CSS stays low-specificity so a later rule does not need an ID or `!important` to win. Standard Ebooks CSS does the opposite on purpose: contextual selectors such as `section[epub|type~="chapter"] h2 + p` keep chapter styles from leaking, without utility classes.

Those two standards fight if they share one Stylelint config. `stylelint-config-standard` alone does not cap specificity, so it will not reject Standard Ebooks selectors. The `web-app` profile adds the low-specificity rules. Applied to Standard Ebooks CSS, those rules fail `selector-max-type`, `selector-no-qualifying-type`, `selector-max-combinators`, and `no-descending-specificity`. The EPUB profile leaves those rules off.

### Select the profile

1. If `strict-css.profile` exists, read its first line. Accept only `web-app`, `epub-standard-ebooks`, or `mixed`.
2. Otherwise infer:
   - `epub-standard-ebooks` when the HTML profile is EPUB, or when the repository tracks `META-INF/container.xml`, `*.opf`, or CSS under an `epub/` or `print/` path and no HTML5 app CSS.
   - `web-app` when the repository has web CSS and none of those EPUB markers.
   - `mixed` when both web CSS and EPUB or print CSS are present.
3. Print the chosen profile. Fail on any other value.
4. In a mixed repository, lint web files with `stylelint.web.config.mjs` and EPUB or print files with `stylelint.epub.config.mjs`. Never apply the web-app specificity caps to Standard Ebooks stylesheets.

## Tools and versions

- Stylelint 18 or later is the CSS linter. Stylelint 18 needs Node.js 22.22.2, 24.15.0, or 26.0.0 and later. It dropped CommonJS-style short paths in `extends` and `plugins`; write full paths such as `stylelint-config-standard`.
- `stylelint-config-standard` is the shared baseline. Stylelint 16 removed stylistic rules; format with Biome or another formatter.
- Biome formats CSS and runs a smaller CSS lint set. If the repository already has `biome.json`, keep Biome and tighten its CSS rules instead of adding a second formatter.
- The profile configs sit on top of that baseline. The web-app config adds low-specificity rules. The EPUB config adds reading-system bans and does not cap specificity.

Pin Stylelint, the standard config, and Biome with the project's lockfile. Run them through `npm ci` or the project's package manager.

Stylelint exits 2 on a lint problem, 78 on a bad config, and 64 on bad CLI usage. Pass `--max-warnings 0`. Do not pass `--allow-empty-input`: a glob that matches nothing must fail.

## Configuration

### Shared baseline: `stylelint.config.mjs`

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

### `web-app`: `stylelint.web.config.mjs`

```javascript
export default {
  extends: ["./stylelint.config.mjs"],
  rules: {
    "selector-max-id": 0,
    "selector-max-specificity": "0,2,0",
    "selector-max-type": 1,
    "selector-max-combinators": 1,
    "selector-no-qualifying-type": true,
    "no-descending-specificity": true,
    "declaration-no-important": true,
  },
};
```

A single class such as `.title` passes. An element reset such as `body` stays within `selector-max-type: 1`. `#app #main #title` fails `selector-max-id` and `selector-max-specificity`. Raise a cap only with a named reason in the config comment.

### `epub-standard-ebooks`: `stylelint.epub.config.mjs`

EPUB reading systems and print CSS reject or ignore several web patterns. Keep a second config. Do not copy the web-app specificity caps into it:

```javascript
export default {
  extends: ["./stylelint.config.mjs"],
  rules: {
    "property-disallowed-list": ["position"],
    "unit-disallowed-list": ["vh", "vw", "dvh", "dvw"],
    "function-disallowed-list": ["calc"],
    "selector-max-id": null,
    "selector-max-specificity": null,
    "selector-max-type": null,
    "selector-max-combinators": null,
    "selector-no-qualifying-type": null,
    "no-descending-specificity": null,
  },
};
```

Drop `calc` from the disallow list only after the target reading systems have been checked. Keep `position: fixed` and viewport units out of EPUB stylesheets. Print stylesheets may use physical units; keep those files on the EPUB/print recipe, not the web recipe.

Leave contextual selectors such as `section[epub|type~="chapter"] > h2` in place. Do not rewrite them into utility classes to satisfy a web-app cap.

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

1. Select the profile and print it before the first lint run.
2. Run `stylelint --max-warnings 0` with the matching config, and `biome check` if present, once and count findings.
3. Fix unknown properties, duplicate declarations, and invalid hex rather than disabling rules.
4. A remaining `stylelint-disable` comment names the rule and gives a reason.
5. If a web-app specificity rule fails a Standard Ebooks stylesheet, the profile is wrong. Switch the profile. Do not flatten the contextual selectors to make the web-app config pass.
6. Move EPUB and print files onto the second config before widening a mixed-repo web glob.

## justfile recipes

List tracked CSS with `git ls-files`. Fail when there are no CSS files. Fail with an install message when Stylelint or Biome is missing. Keep writing formatters out of the gate.

```just
lint-css: lint-css-profile lint-css-web lint-css-epub lint-css-biome

lint-css-profile:
    #!/bin/sh
    set -euf
    profile=web-app
    if [ -f strict-css.profile ]; then
        profile=$(tr -d ' \t\r\n' < strict-css.profile)
    else
        epub=0
        web=0
        git -c core.quotepath=off ls-files -- 'META-INF/container.xml' '*.opf' | grep -q . && epub=1
        if [ -f strict-html.profile ]; then
            html=$(tr -d ' \t\r\n' < strict-html.profile)
            [ "$html" = epub-standard-ebooks ] || [ "$html" = mixed ] && epub=1
        fi
        git -c core.quotepath=off ls-files -- '**/epub/**/*.css' '**/print/**/*.css' '*.epub.css' | grep -q . && epub=1
        git -c core.quotepath=off ls-files -- '*.css' ':!:**/epub/**' ':!:**/print/**' | grep -q . && web=1
        if [ "$epub" -eq 1 ] && [ "$web" -eq 1 ]; then
            profile=mixed
        elif [ "$epub" -eq 1 ]; then
            profile=epub-standard-ebooks
        fi
    fi
    case $profile in
        web-app|epub-standard-ebooks|mixed) ;;
        *) echo "lint-css-profile: unknown profile $profile" >&2; exit 1 ;;
    esac
    echo "css profile: $profile"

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
    profile=web-app
    if [ -f strict-css.profile ]; then
        profile=$(tr -d ' \t\r\n' < strict-css.profile)
    else
        epub=0
        web=0
        git -c core.quotepath=off ls-files -- 'META-INF/container.xml' '*.opf' | grep -q . && epub=1
        if [ -f strict-html.profile ]; then
            html=$(tr -d ' \t\r\n' < strict-html.profile)
            [ "$html" = epub-standard-ebooks ] || [ "$html" = mixed ] && epub=1
        fi
        git -c core.quotepath=off ls-files -- '**/epub/**/*.css' '**/print/**/*.css' '*.epub.css' | grep -q . && epub=1
        git -c core.quotepath=off ls-files -- '*.css' ':!:**/epub/**' ':!:**/print/**' | grep -q . && web=1
        if [ "$epub" -eq 1 ] && [ "$web" -eq 1 ]; then
            profile=mixed
        elif [ "$epub" -eq 1 ]; then
            profile=epub-standard-ebooks
        fi
    fi
    if [ "$profile" = epub-standard-ebooks ]; then
        echo "no web-app CSS in epub-standard-ebooks profile; skipping"
        exit 0
    fi
    command -v stylelint >/dev/null || { echo "install stylelint" >&2; exit 1; }
    IFS='
    '
    if [ "$profile" = mixed ]; then
        set -- $(git -c core.quotepath=off ls-files -- '*.css' ':!:**/epub/**' ':!:**/print/**')
    else
        set -- $(git -c core.quotepath=off ls-files -- '*.css')
    fi
    [ "$#" -gt 0 ] || { echo "lint-css-web: no tracked web CSS files" >&2; exit 1; }
    stylelint --max-warnings 0 --config stylelint.web.config.mjs "$@"

lint-css-epub:
    #!/bin/sh
    set -euf
    profile=web-app
    if [ -f strict-css.profile ]; then
        profile=$(tr -d ' \t\r\n' < strict-css.profile)
    else
        epub=0
        web=0
        git -c core.quotepath=off ls-files -- 'META-INF/container.xml' '*.opf' | grep -q . && epub=1
        if [ -f strict-html.profile ]; then
            html=$(tr -d ' \t\r\n' < strict-html.profile)
            [ "$html" = epub-standard-ebooks ] || [ "$html" = mixed ] && epub=1
        fi
        git -c core.quotepath=off ls-files -- '**/epub/**/*.css' '**/print/**/*.css' '*.epub.css' | grep -q . && epub=1
        git -c core.quotepath=off ls-files -- '*.css' ':!:**/epub/**' ':!:**/print/**' | grep -q . && web=1
        if [ "$epub" -eq 1 ] && [ "$web" -eq 1 ]; then
            profile=mixed
        elif [ "$epub" -eq 1 ]; then
            profile=epub-standard-ebooks
        fi
    fi
    if [ "$profile" = web-app ]; then
        echo "no EPUB or print CSS in web-app profile; skipping"
        exit 0
    fi
    command -v stylelint >/dev/null || { echo "install stylelint" >&2; exit 1; }
    IFS='
    '
    if [ "$profile" = mixed ]; then
        set -- $(git -c core.quotepath=off ls-files -- '**/epub/**/*.css' '**/print/**/*.css' '*.epub.css')
    else
        set -- $(git -c core.quotepath=off ls-files -- '*.css')
    fi
    [ "$#" -gt 0 ] || { echo "lint-css-epub: no tracked EPUB or print CSS files" >&2; exit 1; }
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

Commit `strict-css.profile` when the inferred choice would be wrong. Each recipe repeats the same selection so a check never writes a marker file.

If the repository has no Biome, drop `format-check-css` and `lint-css-biome`, and format with the project's existing CSS formatter in a check-only recipe. A CSS-only repository may compose these into bare `lint` and `format-check`. The router shows how to compose suffixed recipes into `check`.

If every stylesheet is EPUB or print, set the profile to `epub-standard-ebooks` so the web-app caps never run.

## Verify the gate fails

1. Run `just lint-css format-check-css` and confirm it exits 0 and prints the repository profile.
2. On `web-app`, write `color: #gg0000;` in a stylesheet. Confirm `just lint-css-web` exits non-zero, then revert.
3. On `web-app`, write `#app #main #title { color: #000; }`. Confirm `just lint-css-web` reports `selector-max-id` or `selector-max-specificity`, then revert.
4. On `epub-standard-ebooks`, write `position: fixed;` in a stylesheet. Confirm `just lint-css-epub` exits non-zero, then revert.
5. Confirm the profiles do not fight the other standard: run `stylelint --config stylelint.web.config.mjs` on `section[epub|type~="chapter"] h2 + p` and confirm `selector-max-type` or `selector-no-qualifying-type` fails; run the EPUB config on the same file and confirm it passes. Then restore the matching profile.
6. Mis-indent a declaration. Confirm `just format-check-css` exits non-zero, then revert.
7. Run `just lint-css-web` with Stylelint removed from `PATH` and confirm it prints `install stylelint` and fails.
8. Run the full gate and confirm it exits 0.

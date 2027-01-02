# CSS profile detection, configs, and `justfile` recipes

## Stylelint and Biome config templates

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

### `epub-standard-ebooks`: `stylelint.epub.config.mjs`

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

### Biome (`biome.json`)

```json
{
  "css": {
    "formatter": { "enabled": true },
    "linter": { "enabled": true }
  }
}
```

## Profile detection and `justfile` recipes

Define one private `_css-profile` helper recipe that prints `web-app`, `epub-standard-ebooks`, or `mixed` and fails on unknown values without writing marker files. Every profile-dependent CSS recipe calls `profile=$(just _css-profile)` once instead of repeating detection logic.

```just
lint-css: lint-css-profile lint-css-web lint-css-epub lint-css-biome

_css-profile:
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
        web-app|epub-standard-ebooks|mixed) printf '%s\n' "$profile" ;;
        *) echo "_css-profile: unknown profile $profile" >&2; exit 1 ;;
    esac

lint-css-profile:
    @echo "css profile: $(just _css-profile)"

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
    profile=$(just _css-profile)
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
    profile=$(just _css-profile)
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

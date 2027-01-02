# HTML profile detection and `justfile` recipes

Define one private `_html-profile` helper recipe that prints `web-app`, `epub-standard-ebooks`, or `mixed` and fails on unknown values without writing marker files. Every `lint-html-*` recipe calls `profile=$(just _html-profile)` once instead of repeating detection logic.

```just
lint-html: lint-html-profile lint-html-validate lint-html-xml lint-html-epub lint-html-links lint-html-ast

_html-profile:
    #!/bin/sh
    set -euf
    profile=web-app
    if [ -f strict-html.profile ]; then
        profile=$(tr -d ' \t\r\n' < strict-html.profile)
    else
        epub=0
        web=0
        git -c core.quotepath=off ls-files -- 'META-INF/container.xml' '*.opf' | grep -q . && epub=1
        git -c core.quotepath=off ls-files -- '*.xhtml' | grep -q . && git grep -q -e 'xmlns:epub' -e 'epub:type' -- '*.xhtml' && epub=1
        git -c core.quotepath=off ls-files -- '*.html' '*.htm' | grep -q . && web=1
        if [ "$epub" -eq 1 ] && [ "$web" -eq 1 ]; then
            profile=mixed
        elif [ "$epub" -eq 1 ]; then
            profile=epub-standard-ebooks
        fi
    fi
    case $profile in
        web-app|epub-standard-ebooks|mixed) printf '%s\n' "$profile" ;;
        *) echo "_html-profile: unknown profile $profile" >&2; exit 1 ;;
    esac

lint-html-profile:
    @echo "html profile: $(just _html-profile)"

lint-html-validate:
    #!/bin/sh
    set -euf
    command -v html-validate >/dev/null || { echo "install html-validate" >&2; exit 1; }
    profile=$(just _html-profile)
    if [ "$profile" = web-app ] || [ "$profile" = mixed ]; then
        IFS='
        '
        set -- $(git -c core.quotepath=off ls-files -- '*.html' '*.htm')
        [ "$#" -gt 0 ] || { echo "lint-html-validate: no tracked HTML5 files" >&2; exit 1; }
        html-validate --config .htmlvalidate.json --preset recommended --max-warnings 0 --ext=html,htm "$@"
    fi
    if [ "$profile" = epub-standard-ebooks ] || [ "$profile" = mixed ]; then
        IFS='
        '
        set -- $(git -c core.quotepath=off ls-files -- '*.xhtml')
        [ "$#" -gt 0 ] || { echo "lint-html-validate: no tracked XHTML files" >&2; exit 1; }
        html-validate --config .htmlvalidate.epub.json --max-warnings 0 --ext=xhtml "$@"
    fi

lint-html-xml:
    #!/bin/sh
    set -euf
    profile=$(just _html-profile)
    if [ "$profile" = web-app ]; then
        echo "no EPUB XML in web-app profile; skipping"
        exit 0
    fi
    command -v xmllint >/dev/null || { echo "install xmllint" >&2; exit 1; }
    IFS='
    '
    set -- $(git -c core.quotepath=off ls-files -- '*.xhtml' '*.opf' '*.ncx')
    [ "$#" -gt 0 ] || { echo "lint-html-xml: no tracked XHTML or EPUB XML files" >&2; exit 1; }
    xmllint --noout --nonet "$@"

lint-html-epub:
    #!/bin/sh
    set -euf
    profile=$(just _html-profile)
    if [ "$profile" = web-app ]; then
        echo "no EPUB semantics in web-app profile; skipping"
        exit 0
    fi
    IFS='
    '
    set -- $(git -c core.quotepath=off ls-files -- '*.xhtml')
    [ "$#" -gt 0 ] || { echo "lint-html-epub: no tracked XHTML files" >&2; exit 1; }
    for f in "$@"; do
        grep -q 'xmlns:epub=' "$f" || { echo "$f: missing xmlns:epub" >&2; exit 1; }
        grep -q 'epub:type=' "$f" || { echo "$f: missing epub:type" >&2; exit 1; }
    done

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

# Optional. Keep out of the default lint until the first web-app run is clean.
lint-html-vnu:
    #!/bin/sh
    set -euf
    profile=$(just _html-profile)
    if [ "$profile" = epub-standard-ebooks ]; then
        echo "vnu stays off the epub-standard-ebooks profile; skipping"
        exit 0
    fi
    IFS='
    '
    set -- $(git -c core.quotepath=off ls-files -- '*.html' '*.htm')
    [ "$#" -gt 0 ] || { echo "lint-html-vnu: no tracked HTML5 files" >&2; exit 1; }
    if command -v vnu >/dev/null; then
        vnu --errors-only --Werror "$@"
    elif command -v java >/dev/null && [ -f vnu.jar ]; then
        java -jar vnu.jar --errors-only --Werror "$@"
    else
        echo "install vnu or add vnu.jar and Java 17+" >&2
        exit 1
    fi
```

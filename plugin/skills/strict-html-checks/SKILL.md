---
name: strict-html-checks
description: Use when configuring web-app HTML5 or epub-standard-ebooks XHTML5 validator profiles (xmllint, html-validate, lychee, ast-grep, optional vnu) and justfile recipes. Not for writing or editing HTML markup under an existing gate (use writing-html).
---

# Strict HTML checks

Check tracked HTML5 pages or Standard Ebooks XHTML5 with the profile that matches the repository. Load `setup-strict-checks` first for the shared justfile conventions.

## Profiles

Pick one profile for the repository, or both when the tree has both kinds of document. Strict checks must follow the repository's intentional standard.

| Profile | Documents | Required checks | Do not run |
| --- | --- | --- | --- |
| `web-app` | HTML5 pages | `html-validate` with omitted void end tags, `lychee --offline --include-fragments`, optional `vnu` | EPUB `void-style: selfclosing`, `xmllint` as the HTML5 gate |
| `epub-standard-ebooks` | XHTML5 with `xmlns:epub` and `epub:type` | `xmllint --noout --nonet`, `xmlns:epub` and `epub:type` present, `lychee` | default `html-validate` recommended, default `vnu`, `vnu --html` |

`html-validate --preset recommended` expects HTML5 void tags such as `<meta>` and `<link>`. On a Standard Ebooks chapter that writes `<link ... />`, it fails `void-style`. The same EPUB config with `void-style: selfclosing` then fails a web page that writes `<meta>`. One html-validate config cannot serve both profiles.

Default `vnu` on `.xhtml` uses the XML parser and still reports `epub:type` as a disallowed `type` attribute. `vnu --html` also rejects the XML declaration and `xmlns:epub`. Keep `vnu` on the `web-app` profile. Do not point default `vnu` at Standard Ebooks content documents.

`xmllint` proves well-formed XHTML. It does not require `xmlns:epub` or `epub:type`. The EPUB profile adds that check.

### Select the profile

1. If `strict-html.profile` exists, read its first line. Accept only `web-app`, `epub-standard-ebooks`, or `mixed`.
2. Otherwise infer:
   - `epub-standard-ebooks` when the repository tracks `META-INF/container.xml` or `*.opf`, or when tracked `.xhtml` files contain `xmlns:epub` or `epub:type`.
   - `web-app` when the repository tracks `.html` or `.htm` pages and none of those EPUB markers.
   - `mixed` when both EPUB markers and HTML5 pages are present.
3. Print the chosen profile. Fail on any other value.
4. In a mixed repository, run the web-app recipes on HTML5 pages and the EPUB recipes on XHTML content documents. Never apply one profile's validator config to the other profile's files.

## Tools and versions

| Check | Tool | What it catches |
| --- | --- | --- |
| HTML5 lint | `html-validate` | Missing `lang`, missing `alt`, invalid nesting, WCAG rules |
| XHTML5 / EPUB well-formedness | `xmllint --noout --nonet` | Unclosed tags, mismatched tags, namespace errors |
| EPUB semantics | `grep` for `xmlns:epub` and `epub:type` | Content documents that dropped the EPUB namespace or type |
| Local links and fragments | `lychee --offline --include-fragments` | Broken relative links and missing `#id` targets |
| Structural rules | `ast-grep scan` | Project patterns such as a missing skip link |
| Optional HTML5 standard | `vnu` or `java -jar vnu.jar` | Nu Html Checker errors on `web-app` pages |

Pin `html-validate` with the project's lockfile. Pin `lychee` and `ast-grep` in `mise.toml`. `xmllint` comes from libxml2. Record the versions you verified.

`html-validate` searches only `.html` files unless `--ext` lists more. Pass `--ext=html,htm,xhtml`. `--max-warnings 0` makes a warning fail. `--preset recommended` is the default; keep it when you also pass `--rule`.

`xmllint` treats `.xhtml` as XML. Do not pass `--html`: that parser accepts mismatched tags and exits 0. `--nonet` blocks DTD fetches.

`lychee --offline` checks local files only. `--include-fragments` defaults to `anchor-only` and fails when `#id` is missing.

`vnu` needs Java 17 or later. Keep it optional until the first `web-app` run is clean.

## Configuration

### `web-app`: `.htmlvalidate.json`

```json
{
  "extends": ["html-validate:recommended"]
}
```

Add `html-validate:document` for full pages. Add `html-validate:a11y` when accessibility rules should fail the gate. If Prettier formats the HTML, also extend `html-validate:prettier`. Leave `void-style` at the HTML5 default, which omits the end tag.

### `epub-standard-ebooks`: `.htmlvalidate.epub.json`

Use this only when the EPUB profile also runs html-validate. XHTML void elements are self-closing:

```json
{
  "extends": ["html-validate:recommended"],
  "rules": {
    "void-style": ["error", { "style": "selfclosing" }]
  }
}
```

Do not point this file at HTML5 pages. Do not point `.htmlvalidate.json` at Standard Ebooks XHTML.

For ast-grep, commit `sgconfig.yml` and a `rules/` directory. Give each rule `severity: error`. A missing `sgconfig.yml` means the repository has no structural HTML rules yet.

EPUB content documents are XHTML5. Check them with `xmllint` and the EPUB semantic recipe. Keep `html-validate` recommended for HTML5 pages.

## Existing repositories

1. Select the profile and print it before the first lint run.
2. Run each recipe for that profile once and count findings per tool.
3. Fix missing `lang`, missing `alt`, broken fragments, and missing `epub:type` rather than turning rules off.
4. A remaining `html-validate-disable` comment names the rule and gives a reason.
5. For a large backlog, follow the router's baseline and ratchet section.
6. If a web-app rule fails a Standard Ebooks file, the profile is wrong. Switch the profile. Do not weaken the web-app rules to make the EPUB file pass.

## justfile recipes

Each recipe lists tracked files with `git ls-files`, fails when a required language recipe has no files, and fails with an install message when its tool is missing. Config-style emptiness applies only to optional `vnu` when unadopted, and to the unused profile in a single-profile repository.

Define one private `_html-profile` helper recipe that prints `web-app`, `epub-standard-ebooks`, or `mixed` (reading `strict-html.profile` or inferring from tracked files) and have `lint-html-profile`, `lint-html-validate`, `lint-html-xml`, `lint-html-epub`, and optional `lint-html-vnu` call `profile=$(just _html-profile)` rather than duplicating detection blocks. See the complete POSIX sh recipes in [profile-detection.md](references/profile-detection.md).

Commit `strict-html.profile` when the inferred choice would be wrong. An HTML-only repository may name `lint-html` plain `lint`. The router (`setup-strict-checks`) shows how to compose suffixed recipes into `check`.

## Verify the gate fails

1. Run `just lint-html` and confirm it exits 0 and prints the repository profile.
2. On `web-app`, remove `alt` from an `img`. Confirm `just lint-html-validate` reports `wcag/h37` and exits non-zero, then revert.
3. On `epub-standard-ebooks`, leave a `<p>` unclosed in an `.xhtml` file. Confirm `just lint-html-xml` exits non-zero, then revert.
4. On `epub-standard-ebooks`, delete `epub:type` from a content document. Confirm `just lint-html-epub` fails, then revert.
5. Point a link at `#missing`. Confirm `just lint-html-links` reports `Cannot find fragment`, then revert.
6. Confirm the profiles do not fight the other standard: run web-app `html-validate` on a Standard Ebooks chapter that uses `<link ... />` and confirm `void-style` fails; run the EPUB html-validate config on a HTML5 page that uses `<meta>` and confirm `void-style` fails. Then restore the matching profile.
7. Run `just lint-html-validate` with `html-validate` removed from `PATH` and confirm it prints `install html-validate` and fails.
8. Run the full gate and confirm it exits 0.

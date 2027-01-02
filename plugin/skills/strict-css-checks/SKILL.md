---
name: strict-css-checks
description: Use when configuring web-app or epub-standard-ebooks CSS checks with Stylelint 18+, Biome, and profile-specific justfile recipes. Not for writing or editing CSS under an existing gate (use writing-css).
---

# Strict CSS checks

Lint and format-check tracked CSS with the profile that matches the repository. Load `setup-strict-checks` first for the shared justfile conventions.

## Profiles

Pick one profile, or `mixed` when the tree has both. Strict checks must match the repository's intentional standard: `web-app` enforces low specificity so rules never need IDs or `!important`, whereas `epub-standard-ebooks` relies on contextual selectors (`section[epub|type~="chapter"] h2 + p`) and fails `selector-max-type`/`selector-no-qualifying-type`/`selector-max-combinators`/`no-descending-specificity` if linted with web caps.

| Profile | Stylesheets | Specificity | Extra bans |
| --- | --- | --- | --- |
| `web-app` | HTML5 app/site CSS | Low: class selectors, no IDs, no qualifying types | `declaration-no-important` |
| `epub-standard-ebooks` | EPUB/print CSS | High contextual selectors allowed | `position`, viewport units, `calc` until reading systems are checked |

### Select the profile

1. If `strict-css.profile` exists, accept only `web-app`, `epub-standard-ebooks`, or `mixed`.
2. Otherwise infer: `epub-standard-ebooks` when `strict-html.profile` is EPUB or the repo tracks `META-INF/container.xml`, `*.opf`, or `epub/`/`print/` CSS with no web CSS; `web-app` when only web CSS exists; `mixed` when both exist. Print the chosen profile and fail on any other value.
3. In `mixed` repos, lint web files with `stylelint.web.config.mjs` and EPUB/print files with `stylelint.epub.config.mjs`.

## Tools and versions

- **Stylelint 18+** (requires Node.js 22.22.2+, 24.15.0+, or 26.0.0+; use full package names in `extends`/`plugins`) + `stylelint-config-standard`. Pass `--max-warnings 0`; never pass `--allow-empty-input`.
- **Biome** formats CSS and runs secondary CSS lints when `biome.json` exists (`biome check` is check-only; keep `biome format --write` out of the gate).
- Pin Stylelint, `stylelint-config-standard`, and Biome in the lockfile and run via `npm ci` or the repo's package manager.

## Configuration

Put unknown custom syntax in Stylelint 18's `languageOptions.syntax`. Commit a shared baseline (`stylelint.config.mjs`) plus profile configs (`stylelint.web.config.mjs` with `selector-max-id: 0`, `selector-max-specificity: "0,2,0"`, `selector-max-type: 1`, `selector-max-combinators: 1`, `selector-no-qualifying-type: true`, `no-descending-specificity: true`, `declaration-no-important: true`; `stylelint.epub.config.mjs` disabling those specificity rules and disallowing `position`, `vh`/`vw`/`dvh`/`dvw`, and `calc`), and enable Biome CSS formatting/linting if `biome.json` exists. See full config templates and POSIX sh recipes in [profile-detection.md](references/profile-detection.md).

## Existing repositories

1. Select the profile and print it before the first lint run.
2. Run `stylelint --max-warnings 0` with the matching config, and `biome check` if present, once and count findings.
3. Fix unknown properties, duplicate declarations, and invalid hex rather than disabling rules.
4. A remaining `stylelint-disable` comment names the rule and gives a reason.
5. If a web-app specificity rule fails a Standard Ebooks stylesheet, the profile is wrong. Switch the profile. Do not flatten the contextual selectors to make the web-app config pass.
6. Move EPUB and print files onto the second config before widening a mixed-repo web glob.

## justfile recipes

List tracked CSS with `git ls-files`, fail when there are no CSS files, fail with an install message when Stylelint or Biome is missing, and keep writing formatters out of the gate.

Define one private `_css-profile` helper recipe that prints `web-app`, `epub-standard-ebooks`, or `mixed` (reading `strict-css.profile` or inferring from tracked files and `strict-html.profile`) and have `lint-css-profile`, `lint-css-web`, and `lint-css-epub` call `profile=$(just _css-profile)` rather than duplicating detection blocks. See the complete POSIX sh recipes in [profile-detection.md](references/profile-detection.md).

Commit `strict-css.profile` when the inferred choice would be wrong. If every stylesheet is EPUB or print, set the profile to `epub-standard-ebooks` so web-app caps never run. If the repository has no Biome, drop `format-check-css` and `lint-css-biome` and use the project's existing CSS formatter in check-only mode. A CSS-only repository may compose these into bare `lint` and `format-check`; `setup-strict-checks` shows how to compose suffixed recipes into `check`.

## Verify the gate fails

1. Run `just lint-css format-check-css` and confirm it exits 0 and prints the repository profile.
2. On `web-app`, write `color: #gg0000;` in a stylesheet. Confirm `just lint-css-web` exits non-zero, then revert.
3. On `web-app`, write `#app #main #title { color: #000; }`. Confirm `just lint-css-web` reports `selector-max-id` or `selector-max-specificity`, then revert.
4. On `epub-standard-ebooks`, write `position: fixed;` in a stylesheet. Confirm `just lint-css-epub` exits non-zero, then revert.
5. Confirm the profiles do not fight the other standard: run `stylelint --config stylelint.web.config.mjs` on `section[epub|type~="chapter"] h2 + p` and confirm `selector-max-type` or `selector-no-qualifying-type` fails; run the EPUB config on the same file and confirm it passes. Then restore the matching profile.
6. Mis-indent a declaration. Confirm `just format-check-css` exits non-zero, then revert.
7. Run `just lint-css-web` with Stylelint removed from `PATH` and confirm it prints `install stylelint` and fails.
8. Run the full gate and confirm it exits 0.

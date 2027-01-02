---
name: strict-typescript-checks
description: Use when configuring or auditing strict tsconfig.json, tsc, ESLint flat config with typescript-eslint, Vitest, or knip and justfile recipes for TypeScript projects. Not for day-to-day TypeScript edits (use writing-typescript) or standalone JS (use strict-js-checks).
---

# Set up strict TypeScript and JavaScript checks

Make `tsconfig.json` strict, lint with typed ESLint rules, and run `tsc`, ESLint and tests as check-only recipes.

## Tools and versions

- Keep the project's package manager and lockfile (`npm ci`, `pnpm install --frozen-lockfile` or `bun install --frozen-lockfile`).
- If the repository already uses Biome (`biome.json`), keep Biome and tighten its rules instead of adding ESLint.
- Otherwise add these dev dependencies: `typescript`, `eslint`, `typescript-eslint` and `vitest`. Node projects also need `@types/node`. `knip` is optional.
- Check the installed TypeScript version with `npx tsc --version`. `noUncheckedSideEffectImports` needs TypeScript 5.6 or later, and `erasableSyntaxOnly` needs 5.8 or later. On an older version, drop those keys. Do not upgrade TypeScript as a side effect; raise the upgrade as its own change.
- TypeScript 6 no longer loads every `@types` package by default. A Node project needs `"types": ["node"]`, or `process` and other Node globals fail to resolve.

## Configuration

### Strict `tsconfig.json`

```json
{
  "compilerOptions": {
    "target": "ES2023",
    "module": "NodeNext",
    "moduleResolution": "NodeNext",
    "lib": ["ES2023"],
    "types": ["node"],
    "strict": true,
    "noUncheckedIndexedAccess": true,
    "exactOptionalPropertyTypes": true,
    "noImplicitOverride": true,
    "noUncheckedSideEffectImports": true,
    "isolatedModules": true,
    "verbatimModuleSyntax": true,
    "erasableSyntaxOnly": true,
    "noEmit": true,
    "skipLibCheck": true
  },
  "include": ["src/**/*.ts", "test/**/*.ts"]
}
```

- `module: "NodeNext"` with `verbatimModuleSyntax` treats each `.ts` file as ESM or CommonJS from the nearest `package.json`. Without `"type": "module"`, every `import` and `export` fails with TS1287 or TS1295. Add `"type": "module"` for an ESM package. For a package that must stay CommonJS, keep `NodeNext` and drop `verbatimModuleSyntax`, or name ESM sources `.mts`.
- For a browser or bundler app, use `"module": "ESNext"`, `"moduleResolution": "bundler"`, browser `lib` entries and, for React, `"jsx": "react-jsx"`. The `type` rule above does not apply.
- Drop `erasableSyntaxOnly` only if the code deliberately uses enums, namespaces or parameter properties.
- For a separate runtime target, such as a web worker or build scripts, add its own config (for example `tsconfig.worker.json`) and check it in the typecheck recipe too.

### Project references

`tsc --noEmit` does not follow `references`. Run on a solution `tsconfig.json` with `"files": []`, it checks nothing and exits 0. When `references` exist, use build mode, `tsc -b`, instead. A referenced project cannot set `noEmit`; give it `"composite": true`, `"emitDeclarationOnly": true` and an `outDir` such as `.tsbuild/<name>`, and ignore that directory in git. A leaf project that nothing references may keep `noEmit`.

### ESLint flat config

Create `eslint.config.mjs`. Use `defineConfig` from `eslint/config`; `tseslint.config()` is deprecated.

```javascript
import { defineConfig } from "eslint/config";
import tseslint from "typescript-eslint";

export default defineConfig(
  { ignores: ["dist/**", "coverage/**", ".tsbuild/**"] },
  {
    files: ["**/*.{ts,tsx,mts,cts}"],
    extends: [
      tseslint.configs.strictTypeChecked,
      tseslint.configs.stylisticTypeChecked,
    ],
    languageOptions: {
      parserOptions: {
        projectService: { allowDefaultProject: ["*.config.ts"] },
        tsconfigRootDir: import.meta.dirname,
      },
    },
    rules: {
      "@typescript-eslint/switch-exhaustiveness-check": "error",
    },
  },
);
```

- `strictTypeChecked` already turns on `no-floating-promises`, `no-misused-promises`, `no-unsafe-argument` and `no-unnecessary-type-assertion`. `switch-exhaustiveness-check` is not in it, so the config adds it.
- The `strictTypeChecked` preset already enables [`@typescript-eslint/no-deprecated`](https://typescript-eslint.io/rules/no-deprecated/). Before recommending it for other presets, trial it on two or three repositories.
- A custom architecture rule is not proved by this skill's name. Replay it with the fail-closed procedure in `setup-strict-checks`: the output must contain the rule id and the full repair sentence, and the proof fails when the file is ignored or the config is missing. Do not copy `local/no-db-in-controller` here while its ledger says `promoted` is false.
- The project service lints a file only if a `tsconfig.json` includes it. Files such as `vitest.config.ts` sit outside `src` and `test`, so ESLint reports "was not found by the project service". List them in `allowDefaultProject`, or widen the tsconfig `include`. A glob in `allowDefaultProject` may not use `**`, may match at most 8 files by default, and must not also be in a tsconfig `include`.

### Plain JavaScript or Qt JS

For JavaScript with no TypeScript, including Qt/QML helper scripts, use explicit correctness rules and explicit globals:

```javascript
import { defineConfig } from "eslint/config";

export default defineConfig(
  { ignores: ["dist/**"] },
  {
    files: ["**/*.{js,mjs,cjs}"],
    languageOptions: {
      globals: { console: "readonly", process: "readonly" },
    },
    rules: {
      "no-constant-binary-expression": "error",
      "no-dupe-keys": "error",
      "no-undef": "error",
      "no-unreachable": "error",
    },
  },
);
```

If standard ESLint cannot parse Qt `.pragma` files, ignore only those files and add a comment saying why.

## Existing repositories

- Measure first: run `npx tsc --noEmit` (or `npx tsc -b`) and `npx eslint --max-warnings 0 .` before changing code.
- Fix real type and promise defects rather than adding `@ts-ignore`, `@ts-expect-error` or `eslint-disable`. Any suppression that stays names the rule and gives a reason.
- In a large legacy repository, narrow the ESLint `files` globs or the tsconfig `include` to the active directories first, then widen them as code is cleaned up.

## justfile recipes

Expose check-only scripts in `package.json`:

```json
{
  "scripts": {
    "lint": "eslint --max-warnings 0 .",
    "typecheck": "tsc --noEmit",
    "test": "vitest run"
  }
}
```

Use `"typecheck": "tsc -b"` when the project has references. The [Node and TypeScript example](../agent-practice-builds/references/recipes.md#node-and-typescript-with-npm) shows how to wrap existing scripts.

Merge these fragments into the existing justfile and keep any recipe names the project already uses. Swap `npm` for the project's package manager. The `-ts` suffix keeps them apart from other languages. A TypeScript-only repository may compose them into bare `lint`, `typecheck` and `test`. The `setup-strict-checks` skill shows how to compose them into `check` and `ci`, and owns the justfile settings. Recipe bodies run under `sh -eu -c`, so write POSIX sh.

```just
setup-ts:
    npm ci

lint-ts:
    npm run lint

typecheck-ts:
    npm run typecheck

test-ts *args:
    npm test -- "$@"

# Optional. Reports unused files, exports and dependencies. Keep out of check.
deadcode-ts:
    npx knip

# Optional. Diff-scoped mutation testing by default; pass --full for all targets (keep out of check; see mutation-testing).
mutate-ts *args:
    #!/bin/sh
    set -eu
    if [ "${1-}" = "--full" ]; then
        shift
        exec npx stryker run --incremental "$@"
    fi
    if [ "$#" -gt 0 ]; then
        exec npx stryker run --incremental "$@"
    fi
    base=$(git symbolic-ref -q refs/remotes/origin/HEAD 2>/dev/null || printf '%s' 'origin/master')
    merge_base=$(git merge-base "$base" HEAD)
    files=$(git diff --name-only --diff-filter=ACMR "$merge_base" -- '*.ts' '*.tsx' '*.js' '*.mjs' | grep -Ev '(^|/)(tests?|__tests__)/|\.(test|spec)\.' | paste -sd, - || true)
    if [ -z "$files" ]; then
        echo "no changed TypeScript/JavaScript source files against $base; pass --full to run a full scan"
        exit 0
    fi
    exec npx stryker run --incremental --mutate "$files"
```

Add `@stryker-mutator/core` (and the matching runner plugin, such as `@stryker-mutator/vitest-runner`) as dev dependencies before enabling `mutate-ts`. Pass `--full` to run across every configured target, or pass explicit Stryker flags such as `--mutate "<files>"`.

If the project formats with Prettier or Biome, add a non-mutating `format-check-ts` (for example `npx prettier --check .`) to the gate and keep the writing `format-ts` out of it.

`knip` reports findings that often need a person to judge, such as exports used only by tests. Run it by hand or on a schedule until its configuration is clean, then decide whether to gate on it.

## Verify the gate fails

1. Run the composed gate from a fresh shell and confirm it exits 0.
2. Add a disposable floating promise, such as calling an async function without `await`, and a type error. Confirm `lint-ts` and `typecheck-ts` each fail, and so does the gate.
3. Revert the edits and confirm the gate exits 0 again.

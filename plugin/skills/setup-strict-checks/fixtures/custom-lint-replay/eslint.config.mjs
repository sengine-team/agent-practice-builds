import tsParser from "@typescript-eslint/parser";

import noDbInController from "./eslint-rules/no-db-in-controller.mjs";

export default [
  { ignores: [] },
  {
    files: ["src/**/*.ts"],
    languageOptions: {
      parser: tsParser,
      sourceType: "module",
    },
    plugins: {
      local: {
        rules: {
          "no-db-in-controller": noDbInController,
        },
      },
    },
    rules: {
      "local/no-db-in-controller": "error",
    },
  },
];

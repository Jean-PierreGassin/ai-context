import { createRequire } from "node:module";
import path from "node:path";
import bracelessIf from "./braceless-if.mjs";
import controlDepth from "./control-depth.mjs";
import elseAfterExit from "./else-after-exit.mjs";
import unnamedLiteral from "./unnamed-literal.mjs";

const resolvers = [path.join(process.cwd(), "package.json"), process.argv[1]].map((origin) => createRequire(origin));

function load(name) {
  for (const resolve of resolvers) {
    try {
      return resolve(name);
    } catch {
      continue;
    }
  }

  return null;
}

const typescript = load("typescript-eslint");
const vueParser = load("vue-eslint-parser");
const scriptFiles = ["**/*.js", "**/*.jsx", "**/*.mjs", "**/*.cjs"];
const typescriptFiles = ["**/*.ts", "**/*.tsx", "**/*.mts", "**/*.cts"];
const vueFiles = ["**/*.vue"];
const testAndConfigFiles = [
  "**/test/**",
  "**/tests/**",
  "**/__tests__/**",
  "**/spec/**",
  "**/specs/**",
  "**/*.test.*",
  "**/*.spec.*",
  "**/*_test.*",
  "**/config/**",
  "**/migrations/**",
  "**/database/**",
  "**/fixtures/**",
  "**/seeders/**",
  "**/factories/**",
  "**/*.config.*",
];

export default [
  {
    files: scriptFiles,
    languageOptions: { parserOptions: { ecmaFeatures: { jsx: true } } },
  },
  typescript && {
    files: typescriptFiles,
    languageOptions: { parser: typescript.parser },
  },
  vueParser && {
    files: vueFiles,
    languageOptions: {
      parser: vueParser,
      parserOptions: { parser: typescript?.parser, extraFileExtensions: [".vue"] },
    },
  },
  {
    files: [...scriptFiles, ...typescriptFiles, ...vueFiles],
    linterOptions: { reportUnusedDisableDirectives: "off" },
    plugins: {
      personal: {
        rules: {
          "braceless-if": bracelessIf,
          "control-depth": controlDepth,
          "else-after-exit": elseAfterExit,
          "unnamed-literal": unnamedLiteral,
        },
      },
    },
    rules: {
      "max-lines-per-function": ["error", { max: 50, skipBlankLines: false, skipComments: false }],
      "personal/braceless-if": "error",
      "personal/control-depth": ["error", { max: 3 }],
      "personal/else-after-exit": "error",
      "personal/unnamed-literal": "error",
    },
  },
  {
    files: testAndConfigFiles,
    rules: { "personal/unnamed-literal": "off" },
  },
].filter(Boolean);

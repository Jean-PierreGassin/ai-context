import { createRequire } from "node:module";
import path from "node:path";
import bracelessIf from "./braceless-if.mjs";
import elseAfterExit from "./else-after-exit.mjs";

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
const namedLiterals = {
  ignore: [-2, -1, 0, 1, 2],
  ignoreArrayIndexes: true,
  ignoreDefaultValues: true,
  ignoreClassFieldInitialValues: true,
};
const magicNumbers = typescript
  ? [
      "@typescript-eslint/no-magic-numbers",
      {
        ...namedLiterals,
        ignoreEnums: true,
        ignoreNumericLiteralTypes: true,
        ignoreReadonlyClassProperties: true,
        ignoreTypeIndexes: true,
      },
    ]
  : ["no-magic-numbers", namedLiterals];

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
      personal: { rules: { "braceless-if": bracelessIf, "else-after-exit": elseAfterExit } },
      ...(typescript && { "@typescript-eslint": typescript.plugin }),
    },
    rules: {
      "max-depth": ["error", { max: 3 }],
      "max-lines-per-function": ["error", { max: 50, skipBlankLines: false, skipComments: false }],
      "personal/braceless-if": "error",
      "personal/else-after-exit": "error",
      [magicNumbers[0]]: ["error", magicNumbers[1]],
    },
  },
  {
    files: testAndConfigFiles,
    rules: { [magicNumbers[0]]: "off" },
  },
].filter(Boolean);

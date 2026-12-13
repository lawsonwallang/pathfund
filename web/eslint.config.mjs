// Next.js rules (React, hooks, accessibility, TypeScript) plus a few of our own;
// eslint-config-prettier last, so formatting is left to Prettier.
import nextVitals from "eslint-config-next/core-web-vitals";
import nextTypescript from "eslint-config-next/typescript";
import prettier from "eslint-config-prettier";

const config = [
  ...nextVitals,
  ...nextTypescript,
  {
    rules: {
      "@typescript-eslint/no-explicit-any": "error",
      "@typescript-eslint/no-unused-vars": "error",
      "no-console": "error",
    },
  },
  prettier,
  { ignores: [".next/", "node_modules/", "next-env.d.ts", "src/lib/api-types.ts"] },
];

export default config;

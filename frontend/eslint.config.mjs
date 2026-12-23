import { fixupPluginRules } from "@eslint/compat";
import imports from "eslint-plugin-import";
import a11y from "eslint-plugin-jsx-a11y";
import react from "eslint-plugin-react";
import next from "@next/eslint-plugin-next";
import hooks from "eslint-plugin-react-hooks";
import ts from "typescript-eslint";

const config = [
  { ignores: [".next/**", "node_modules/**", "playwright-report/**", "test-results/**", "next-env.d.ts"] },
  ...ts.configs.recommended,
  {
    files: ["**/*.{js,jsx,ts,tsx,mjs}"],
    settings: { react: { version: "detect" } },
    // These plugins still target ESLint 9. Keep the compatibility bridge
    // and matching npm peer overrides until they declare ESLint 10 support.
    plugins: {
      "@next/next": next,
      "react-hooks": hooks,
      react: fixupPluginRules(react),
      "jsx-a11y": fixupPluginRules(a11y),
      import: fixupPluginRules(imports),
    },
    rules: {
      ...react.configs.recommended.rules,
      "react/react-in-jsx-scope": "off",
      "react/prop-types": "off",
      "import/no-anonymous-default-export": "warn",
      "jsx-a11y/alt-text": ["warn", { elements: ["img"], img: ["Image"] }],
      "jsx-a11y/aria-props": "warn",
      "jsx-a11y/aria-proptypes": "warn",
      "jsx-a11y/aria-unsupported-elements": "warn",
      "jsx-a11y/role-has-required-aria-props": "warn",
      "jsx-a11y/role-supports-aria-props": "warn",
      ...next.configs.recommended.rules,
      ...next.configs["core-web-vitals"].rules,
      "react-hooks/rules-of-hooks": "error",
      "react-hooks/exhaustive-deps": "warn",
    },
  },
];

export default config;

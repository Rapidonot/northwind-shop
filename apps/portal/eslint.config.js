import js from "@eslint/js";
import reactHooks from "eslint-plugin-react-hooks";
import globals from "globals";
import tseslint from "typescript-eslint";

export default tseslint.config(
  { ignores: ["dist", "test-results"] },
  js.configs.recommended,
  ...tseslint.configs.recommended,
  reactHooks.configs.flat.recommended,
  { languageOptions: { globals: globals.browser } },
  // Row #36, item 3: the assistant's answer is rendered as React nodes only. Nothing in the portal
  // may write HTML from a string: model text, card fields or anything else.
  {
    files: ["src/**/*.{ts,tsx}"],
    ignores: ["src/**/*.test.{ts,tsx}"],
    rules: {
      "no-restricted-syntax": [
        "error",
        { selector: "JSXAttribute[name.name='dangerouslySetInnerHTML']", message: "No HTML from strings (row #36, item 3)." },
        { selector: "MemberExpression[property.name=/^(innerHTML|outerHTML)$/]", message: "No HTML from strings (row #36, item 3)." },
        { selector: "CallExpression[callee.property.name='insertAdjacentHTML']", message: "No HTML from strings (row #36, item 3)." },
      ],
    },
  },
);

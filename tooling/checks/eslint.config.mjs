import js from "@eslint/js";
import globals from "globals";

export default [
  { ignores: ["static/vendor/**"] },
  { ...js.configs.recommended, files: ["static/**/*.js"],
    languageOptions: { globals: { ...globals.browser, Terminal: "readonly", FitAddon: "readonly", WebglAddon: "readonly" } },
    rules: { ...js.configs.recommended.rules, eqeqeq: ["error", "smart"] } },
];

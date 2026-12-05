// ESLint 9 (eslint-config-expo, eslint-plugin-react henuz ESLint 10'u desteklemiyor).
const { defineConfig } = require("eslint/config");
const expoConfig = require("eslint-config-expo/flat");

module.exports = defineConfig([
  expoConfig,
  {
    ignores: ["src/api/generated/**", "coverage/**", ".expo/**", "dist/**"],
  },
]);

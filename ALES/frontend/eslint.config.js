import react from 'eslint-plugin-react';
import reactHooks from 'eslint-plugin-react-hooks';
import globals from 'globals';

export default [
  {
    files: ['**/*.{js,jsx}'],
    languageOptions: {
      ecmaVersion: 2022,
      sourceType: 'module',
      parserOptions: { ecmaFeatures: { jsx: true } },
      globals: { ...globals.browser, ...globals.react },
    },
    plugins: {
      react,
      'react-hooks': reactHooks,
    },
    rules: {
      // Catch references to variables that don't exist (e.g. setMemoryItems).
      'no-undef': 'error',
      // Catch JSX references to undefined components/vars.
      'react/jsx-no-undef': 'error',
      // Hooks rules.
      'react-hooks/rules-of-hooks': 'error',
      'react-hooks/exhaustive-deps': 'warn',
    },
  },
];

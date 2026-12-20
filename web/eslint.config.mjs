// Airbnb(airbnb-extended) 베이스 + 프로젝트 강제 규칙 레이어

import js from '@eslint/js';
import globals from 'globals';
import { configs, plugins } from 'eslint-config-airbnb-extended';
import preferArrow from 'eslint-plugin-prefer-arrow-functions';
import nextPlugin from '@next/eslint-plugin-next';

export default [
  // ── Airbnb 베이스 (airbnb-extended, flat) ──
  { ignores: ['dist/**', 'build/**', 'node_modules/**', 'coverage/**', '.next/**', 'next-env.d.ts'] },
  js.configs.recommended,
  { languageOptions: { globals: { ...globals.browser, ...globals.node } } },
  nextPlugin.configs['core-web-vitals'],
  plugins.stylistic,
  plugins.importX,
  plugins.react,
  plugins.reactHooks,
  plugins.reactA11y,
  plugins.typescriptEslint,
  ...configs.base.recommended,
  ...configs.react.recommended,
  ...configs.base.typescript,
  ...configs.react.typescript,

  // ── 강제 규칙 레이어 (Airbnb 위에 덮어쓰기) ──
  {
    files: ['**/*.{js,jsx,ts,tsx,mjs,cjs}'],
    plugins: { 'prefer-arrow-functions': preferArrow },
    rules: {
      // 1) function 선언 금지 → 화살표 함수 강제 (컴포넌트도 const App = () => {})
      'prefer-arrow-functions/prefer-arrow-functions': ['error', { returnStyle: 'unchanged' }],
      'func-style': ['error', 'expression', { allowArrowFunctions: true }],
      'prefer-arrow-callback': ['error', { allowNamedFunctions: false }],
      'no-var': 'error',
      'prefer-const': 'error',

      // 2) React 핸들러: JSX에 인라인 함수/bind 금지 → 안정 참조로 강제
      //    통과: useCallback / 모듈스코프 / props 핸들러. 금지: 인라인 익명 + 컴포넌트내 일반 화살표(매 렌더 새 함수).
      //    이름 handle<Event>/on<Event> 는 컨벤션(린트가 이름까지는 강제 못 함).
      'react/jsx-no-bind': ['error', {
        allowArrowFunctions: false,
        allowFunctions: false,
        allowBind: false,
        ignoreRefs: true,
      }],

      // 3) 잘게 분리 유도 (길이·복잡도·깊이 상한 → 컴포넌트/함수 분할 압박)
      'max-lines-per-function': ['warn', {
        max: 60, skipBlankLines: true, skipComments: true, IIFEs: true,
      }],
      complexity: ['warn', 12],
      'max-depth': ['warn', 4],
      'max-lines': ['warn', { max: 300, skipBlankLines: true, skipComments: true }],

      // 공통 함수/로직 분리 보조
      'no-duplicate-imports': 'error',
      eqeqeq: ['error', 'always'],
    },
  },

  // ── 프로젝트 조정 (Next.js + React 19 + TS): 베이스 규칙 중 이 스택과 부딪치는 것만 맞춘다 ──
  {
    files: ['**/*.{ts,tsx,mjs}'],
    rules: {
      // 새 JSX 변환이라 React import가 필요 없다.
      'react/react-in-jsx-scope': 'off',
      // 강제 레이어의 화살표 함수 규칙과 맞춘다(컴포넌트도 화살표).
      'react/function-component-definition': ['error', {
        namedComponents: 'arrow-function', unnamedComponents: 'arrow-function',
      }],
      // `import type`과 값 import를 따로 쓰는 것을 중복으로 세지 않는다.
      'no-duplicate-imports': 'off',
      'import-x/no-duplicates': 'error',
      // TS 선택 props는 기본값 선언 없이 쓴다.
      'react/require-default-props': 'off',
      'react/jsx-one-expression-per-line': 'off',
      '@stylistic/max-len': ['error', {
        code: 120, ignoreStrings: true, ignoreTemplateLiterals: true, ignoreComments: true, ignoreUrls: true,
      }],
    },
  },

  // 설정 파일(next.config·eslint.config)은 함수선언/길이 허용
  {
    files: ['**/*.config.{js,mjs,cjs,ts}'],
    rules: {
      'func-style': 'off',
      'prefer-arrow-functions/prefer-arrow-functions': 'off',
      'max-lines-per-function': 'off',
    },
  },
];

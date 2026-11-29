const jestJupyterLab = require('@jupyterlab/testutils/lib/jest-config');

// JupyterLab's own list, with @jupyterlab/: the tests of the view model load
// @jupyterlab/notebook, whose widgets load the web components. In JupyterLab
// 4.7, @jupyterlab/apputils imports htmlparser2 and the packages it loads.
const esModules = [
  '@codemirror',
  '@marijn',
  '@microsoft',
  '@jupyter/react-components',
  '@jupyter/web-components',
  '@jupyter/ydoc',
  '@jupyterlab/',
  'color',
  'dom-serializer',
  'domelementtype',
  'domhandler',
  'domutils',
  'entities',
  'exenv-es6',
  'htmlparser2',
  'lib0',
  'marked',
  'nanoid',
  'vscode-ws-jsonrpc',
  'y-protocols',
  'y-websocket',
  'yjs'
].join('|');

const baseConfig = jestJupyterLab(__dirname);

module.exports = {
  ...baseConfig,
  automock: false,
  collectCoverageFrom: [
    'src/**/*.{ts,tsx}',
    '!src/**/*.d.ts',
    '!src/**/.ipynb_checkpoints/*'
  ],
  coverageReporters: ['lcov', 'text'],
  testRegex: 'src/.*/.*.spec.ts[x]?$',
  // The innermost package of the path decides, as in JupyterLab 4.7: a
  // listed package is installed inside an unlisted one too.
  transformIgnorePatterns: [
    `/node_modules/(?!${esModules})(?:@[^/]+/)?[^/]+(?!.*/node_modules/)`
  ]
};

/**
 * Configuration for the smoke tests of Whybook in JupyterLite: a static site
 * that `jlpm build:lite` writes to lite/_output, with the extensions of the
 * Python environment, and the Pyodide kernel, which loads from jsDelivr.
 */
const path = require('path');

const port = process.env.EPI_LITE_TEST_PORT ?? '8875';

module.exports = {
  testDir: '.',
  // The Pyodide kernel and pandas load in each test's new browser context.
  timeout: 180 * 1000,
  retries: process.env.CI ? 1 : 0,
  reporter: [
    [process.env.CI ? 'github' : 'list'],
    [
      'html',
      { open: 'never', outputFolder: path.join(__dirname, 'playwright-report') }
    ]
  ],
  outputDir: path.join(__dirname, 'test-results'),
  use: {
    baseURL: `http://127.0.0.1:${port}`,
    viewport: { width: 1600, height: 1000 },
    trace: 'retain-on-first-failure',
    // A Chromium to use instead of the build Playwright downloads.
    ...(process.env.EPI_CHROMIUM
      ? { launchOptions: { executablePath: process.env.EPI_CHROMIUM } }
      : {})
  },
  webServer: {
    command: `python -m http.server ${port} --bind 127.0.0.1 --directory _output`,
    url: `http://127.0.0.1:${port}/lab/index.html`,
    reuseExistingServer: !process.env.CI
  }
};

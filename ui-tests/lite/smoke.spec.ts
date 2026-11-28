/**
 * Whybook in JupyterLite, where no server runs and the Pyodide kernel runs
 * in the browser. Each test opens the site in a new browser context, so the
 * notebooks it saves start from empty browser storage.
 */
import type { Page } from '@playwright/test';
import { expect, test } from '@playwright/test';
import { readFileSync } from 'fs';
import * as path from 'path';

const PYODIDE = {
  name: 'python',
  display_name: 'Python (Pyodide)',
  language: 'python'
};

/** JupyterLite's JupyterLab, once its layout is restored. */
async function openLab(page: Page): Promise<void> {
  await page.goto('lab/index.html');
  await page.waitForFunction(() => (window as any).jupyterapp);
  await page.evaluate(() => (window as any).jupyterapp.restored);
}

/** Save a notebook in the browser's storage, where JupyterLite keeps files. */
async function saveNotebook(
  page: Page,
  file: string,
  notebook: unknown
): Promise<void> {
  await page.evaluate(
    async ({ file, notebook }) => {
      await (window as any).jupyterapp.serviceManager.contents.save(file, {
        type: 'notebook',
        format: 'json',
        content: notebook
      });
    },
    { file, notebook }
  );
}

async function openInWhybook(page: Page, file: string): Promise<void> {
  await page.evaluate(async (file: string) => {
    await (window as any).jupyterapp.commands.execute('docmanager:open', {
      path: file,
      factory: 'Whybook'
    });
  }, file);
  await expect(page.locator('.jp-Epi-bench')).toBeVisible();
}

/** Pyodide loads from jsDelivr when the kernel starts. */
async function kernelIdle(page: Page): Promise<void> {
  await page.waitForFunction(
    () =>
      (window as any).jupyterapp.shell.currentWidget?.context?.sessionContext
        ?.session?.kernel?.status === 'idle',
    null,
    { timeout: 120000 }
  );
}

/** A notebook of code cells for the Pyodide kernel. */
function notebook(sources: string[]): unknown {
  return {
    nbformat: 4,
    nbformat_minor: 5,
    metadata: { kernelspec: PYODIDE, language_info: { name: 'python' } },
    cells: sources.map((source, i) => ({
      cell_type: 'code',
      id: `cell-${i}`,
      metadata: {},
      source,
      outputs: [],
      execution_count: null
    }))
  };
}

test('opens a stored notebook with the variables of its last execution', async ({
  page
}) => {
  const demo = path.join(
    __dirname,
    '..',
    '..',
    'examples',
    'pain_diary',
    'pain_diary_cohort_6h.ipynb'
  );
  await openLab(page);
  await saveNotebook(
    page,
    'demo.ipynb',
    JSON.parse(readFileSync(demo, 'utf8'))
  );
  await openInWhybook(page, 'demo.ipynb');
  await expect(page.locator('.jp-Epi-variables .jp-Epi-stale-note')).toHaveText(
    /^\d+ from the last run, not in the kernel\. Run all$/
  );
  await expect(
    page.locator('.jp-Epi-variable[data-variable="diary"]')
  ).toHaveClass(/jp-mod-stale/);
});

test('turns the questions off, as JupyterLite has no server', async ({
  page
}) => {
  await openLab(page);
  await saveNotebook(page, 'questions.ipynb', notebook(['x = 1']));
  await openInWhybook(page, 'questions.ipynb');
  await expect(
    page.locator('.jp-Epi-questions .jp-Epi-unsupported')
  ).toHaveText(
    "Questions need Whybook's server extension, and JupyterLite has no server."
  );
});

test('lists the columns of a data frame after Run all', async ({ page }) => {
  await openLab(page);
  await saveNotebook(
    page,
    'visits.ipynb',
    notebook([
      'import pandas as pd\n\nvisits = pd.DataFrame({"arm": ["A", "B", "B"], "pain": [5.0, 4.0, 3.5]})'
    ])
  );
  await openInWhybook(page, 'visits.ipynb');
  await kernelIdle(page);
  await page.locator('.jp-Epi-runall').click();
  const variable = page.locator('.jp-Epi-variable[data-variable="visits"]');
  await expect(variable).toContainText('3 × 2', { timeout: 60000 });
  await variable.click();
  // The kernel code summarises frames with narwhals, which Pyodide installs
  // only for an import that it finds in a request's code.
  await expect(
    page.locator('.jp-Epi-contents .jp-Epi-column .jp-Epi-item-name')
  ).toHaveText(['arm', 'pain']);
});

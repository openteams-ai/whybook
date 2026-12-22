/**
 * The rows that a step of a cell lost, repeated or added show on the cell's
 * chips (design iteration 1.178). The kernel counts them on the live tables
 * while the cell runs, with no list of library functions, and the notebook
 * keeps the counts with the cell's analysis.
 *
 * No model is called: a kept answer names the default of the merge, and the
 * fixture aborts each request to a model's route.
 */
import type { IJupyterLabPageFixture } from '@jupyterlab/galata';
import type { Locator } from '@playwright/test';

import { HOW, keptDefaults } from './defaults';
import { expect, test } from './fixtures';
import { tooltipLines } from './tooltips';

// Subject 1 eats twice in set 2, and subject 2 twice: their samples of set 2 match two rows each.
const CODE = [
  [
    'import pandas as pd',
    "samples = pd.DataFrame({'Subject': ['1', '1', '2', '2', '3'], 'Set': ['2', '3', '2', 'Stool', '2'], 'tca': [0.1, 0.4, 0.3, 0.2, 0.5]})",
    "diet = pd.DataFrame({'Subject': ['1', '1', '1', '2', '2'], 'Set': ['2', '2', '3', '2', '2'], 'dairy': [1, 0, 1, 1, 0]})"
  ].join('\n'),
  "merged = samples.merge(diet, on=['Subject', 'Set'])",
  "high = samples[samples['tca'] > 4]"
];

async function open(page: IJupyterLabPageFixture, file: string): Promise<void> {
  await page.evaluate(async (file: string) => {
    await (window as any).jupyterapp.commands.execute('docmanager:open', {
      path: file,
      factory: 'Whybook'
    });
  }, file);
  await expect(page.locator('.jp-Epi-bench')).toBeVisible();
  await page.waitForFunction(
    () =>
      (window as any).jupyterapp.shell.currentWidget?.context?.sessionContext
        ?.session?.kernel?.status === 'idle',
    null,
    { timeout: 120000 }
  );
}

/** Write the notebook, open it in Whybook, and run it. */
async function openAndRun(
  page: IJupyterLabPageFixture,
  file: string
): Promise<void> {
  const notebook = {
    cells: CODE.map((source, index) => ({
      cell_type: 'code',
      execution_count: null,
      id: `cell-${index}`,
      metadata: {},
      outputs: [],
      source
    })),
    metadata: {
      kernelspec: {
        display_name: 'Python 3 (ipykernel)',
        language: 'python',
        name: 'python3'
      }
    },
    nbformat: 4,
    nbformat_minor: 5
  };
  await page.contents.uploadContent(JSON.stringify(notebook), 'text', file);
  await open(page, file);
  await page.locator('.jp-Epi-runall').click();
}

function chipsOf(page: IJupyterLabPageFixture, cell: string): Locator {
  return page.locator(
    `.jp-Epi-bench .jp-Epi-cell[data-cell-id="${cell}"] .jp-Epi-chip`
  );
}

test('shows on the chip of a merge how many rows it lost and added, and in its tooltip and popover which rows it changed', async ({
  page,
  tmpPath
}) => {
  await keptDefaults(page, { 'DataFrame.merge': [HOW] });
  await openAndRun(page, `${tmpPath}/diet.ipynb`);
  const chip = chipsOf(page, 'cell-1').filter({ hasText: 'inner join' });
  // As many rows come out as go in, and only one sample is there once.
  await expect(chip).toHaveText('inner join −2 +2', {
    timeout: 120000
  });
  const words = '2 of the 5 rows of samples are there 2 times, and 2 are gone.';
  expect(await tooltipLines(page, chip)).toEqual([
    "how = 'inner'",
    'parameter how of DataFrame.merge, line 1',
    '5 → 5 rows',
    words
  ]);
  await chip.click();
  await expect(
    page.locator('.jp-Epi-popover .jp-Epi-decision-rows')
  ).toContainText(words);
});

test('shows a chip of its own for a step that no decision names', async ({
  page,
  tmpPath
}) => {
  await openAndRun(page, `${tmpPath}/sum.ipynb`);
  const chip = chipsOf(page, 'cell-2').filter({ hasText: 'left' });
  await expect(chip).toHaveText('samples[…] 0 left', {
    timeout: 120000
  });
});

test('keeps the rows in the notebook, for a reader who has not run it', async ({
  page,
  tmpPath
}) => {
  await keptDefaults(page, { 'DataFrame.merge': [HOW] });
  const file = `${tmpPath}/kept.ipynb`;
  await openAndRun(page, file);
  const chip = chipsOf(page, 'cell-1').filter({ hasText: 'inner join' });
  const text = 'inner join −2 +2';
  await expect(chip).toHaveText(text, { timeout: 120000 });
  // The reader has neither the kernel nor an answer about merge.
  await page.unroute(/\/whybook\/defaults(\?|$)/);
  await page.evaluate(async () => {
    const app = (window as any).jupyterapp;
    const { context } = app.shell.currentWidget;
    await context.save();
    await context.sessionContext.shutdown();
    app.shell.currentWidget.close();
  });
  await open(page, file);
  await expect(chip).toHaveText(text);
});

/**
 * The chip of a join says what the join did to the rows in the cell's last
 * run (design iteration 1.177). A merge on a filtered frame whose keys repeat
 * in the other frame, as the diet merge of the capsule-gut case, shows
 * `left join · +2 rows`, and its tooltip and its popover say which rows the
 * merge repeats.
 *
 * No model is called: the server has no model connected, and the fixture
 * aborts each request to a model's route.
 */
import type { IJupyterLabPageFixture } from '@jupyterlab/galata';

import { expect, test } from './fixtures';
import { tooltipLines } from './tooltips';

// Subject 1 eats twice in set 2, and subject 2 twice: their samples of set 2 match two rows each.
const CODE = [
  [
    'import pandas as pd',
    "samples = pd.DataFrame({'Subject': ['1', '1', '2', '2', '3'], 'Set': ['2', '3', '2', 'Stool', '2'], 'tca': [0.1, 0.4, 0.3, 0.2, 0.5]})",
    "diet = pd.DataFrame({'Subject': ['1', '1', '1', '2', '2'], 'Set': ['2', '2', '3', '2', '2'], 'dairy': [1, 0, 1, 1, 0]})"
  ].join('\n'),
  "merged = samples[samples['Set'].isin(['2', '3'])].merge(diet, on=['Subject', 'Set'], how='left')"
];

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
  await page.locator('.jp-Epi-runall').click();
}

test('shows on the chip of a merge of a filtered frame the rows that it adds, and in its tooltip and popover the rows that it repeats', async ({
  page,
  tmpPath
}) => {
  await openAndRun(page, `${tmpPath}/diet.ipynb`);
  const chip = page.locator('[data-cell-id="cell-1"] .jp-Epi-chip', {
    hasText: 'left join'
  });
  // 4 samples of sets 2 and 3 go in, and 6 rows come out.
  await expect(chip).toHaveText('left join · +2 rows', { timeout: 120000 });
  await expect(chip.locator('.jp-Epi-chip-rows')).toHaveText(' · +2 rows');
  const words =
    '4 rows of samples become 6. 2 of them match 2 rows of diet, so the merge repeats them.';
  expect(await tooltipLines(page, chip)).toEqual([
    "how = 'left'",
    'parameter how of merge, line 1',
    words
  ]);
  await chip.click();
  await expect(
    page.locator('.jp-Epi-popover .jp-Epi-decision-rows')
  ).toHaveText(words);
});

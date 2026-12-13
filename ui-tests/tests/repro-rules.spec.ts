/**
 * The batch rule, the order rule and the order of the chips (design
 * iterations 1.163 to 1.165), from three published analyses that the owner
 * opened in Whybook with no model.
 *
 * - A column named as a batch, such as the lane of a sequencer, beside the
 *   species that a cell compares asks "Is lane confounded with species?",
 *   in "Worth asking next" and first in the questions of the lane dropped
 *   onto the species. Its answer names the lanes that hold one species only.
 * - A table of samples with many measures asks whether its main variation
 *   follows the order of the samples, and the answer names the place where
 *   the profile shifts most. An ID that numbers mice, such as MouseID, asks
 *   that question in place of how MouseID relates to the outcome.
 * - The layout of a figure shows after the other chips of its card.
 *
 * No model is called: the server has no model connected, and the fixture
 * aborts each request to a model's route.
 */
import type { IJupyterLabPageFixture } from '@jupyterlab/galata';
import type { Locator } from '@playwright/test';

import { expect, test } from './fixtures';

/** 26 samples in 5 lanes, as in Lin et al. (2014): one lane holds both species. */
const SAMPLES = [
  'import pandas as pd\n\nsamples = pd.DataFrame({\n    "lane": ["L1"] * 5 + ["L2"] * 6 + ["L3"] * 4 + ["L4"] * 6 + ["L5"] * 5,\n    "species": ["human"] * 11 + ["human", "human", "mouse", "mouse"] + ["mouse"] * 11,\n    "tissue": [f"t{i % 13}" for i in range(26)],\n})\nsamples["sample"] = [f"S{i:02d}" for i in range(26)]\nsamples.head()',
  'human = samples[samples["species"] == "human"]\nlen(human)'
];

/** 150 OTUs of 100 samples, as percent of each sample: a contaminant in the first 40. */
const TABLE = [
  'import numpy as np\nimport pandas as pd\n\nrng = np.random.default_rng(4)\nnames = [f"S{i:03d}" for i in range(1, 101)]\nsheet = pd.DataFrame({"sample": names, "type": ["meconium", "control"] * 50})\n_counts = pd.DataFrame(rng.poisson(20, size=(150, 100)), index=[f"OTU_{i}" for i in range(150)], columns=names)\n_counts.iloc[:5, :40] += 200\npercent = _counts / _counts.sum() * 100\ndel _counts\npercent.shape'
];

/** 60 mice, numbered 1 to 30 in each of two rounds, with 12 measures, and a model of marbles buried. */
const MICE = [
  'import numpy as np\nimport pandas as pd\n\nrng = np.random.default_rng(5)\nmice = pd.DataFrame(rng.normal(size=(60, 12)), columns=[f"OFT_{c}" for c in "abcdefghijkl"])\nmice.insert(0, "MouseID", list(range(1, 31)) * 2)\nmice.insert(1, "Donor", np.repeat(["C1", "A2", "C3", "A4"], 15))\nmice["MB_buried"] = rng.normal(8, 2, 60)\nmice.shape',
  'import statsmodels.formula.api as smf\n\nmarbles = smf.ols("MB_buried ~ Donor", data=mice).fit()\nmarbles.params'
];

/** A figure of two panels beside a constant of the analysis, as in the fetal gut notebook. */
const FIGURE = [
  'import matplotlib.pyplot as plt\n\nfig, axes = plt.subplots(2, 1, sharex=True)\nMIN_READS = 100'
];

/** Write a notebook with these code cells. */
async function newNotebook(
  page: IJupyterLabPageFixture,
  file: string,
  code: string[]
): Promise<void> {
  const notebook = {
    cells: code.map((source, index) => ({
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
}

/** Open a notebook in the Whybook view, wait for its kernel, and run every cell. */
async function openAndRun(
  page: IJupyterLabPageFixture,
  file: string
): Promise<void> {
  await page.evaluate(async (file: string) => {
    await (window as any).jupyterapp.commands.execute('docmanager:open', {
      path: file,
      factory: 'Whybook'
    });
  }, file);
  await expect(page.locator('.jp-Epi-bench')).toBeVisible();
  await expect(page.locator('.jp-Epi-bench .jp-Epi-loading')).toHaveCount(0);
  await page.waitForFunction(
    () =>
      (window as any).jupyterapp.shell.currentWidget?.context?.sessionContext
        ?.session?.kernel?.status === 'idle',
    null,
    { timeout: 120000 }
  );
  await page.locator('.jp-Epi-runall').click();
}

/** The questions of "Worth asking next", by their words. */
function nextSteps(page: IJupyterLabPageFixture): Locator {
  return page.locator('.jp-Epi-exploration .jp-Epi-next');
}

/** Ask a question of "Worth asking next" and wait for the card of its answer. */
async function askNext(
  page: IJupyterLabPageFixture,
  text: string
): Promise<Locator> {
  const step = nextSteps(page).filter({ hasText: text });
  await expect(step).toBeVisible({ timeout: 60000 });
  await step.getByRole('button', { name: 'Ask', exact: true }).click();
  const card = page.locator('.jp-Epi-bench .jp-Epi-cell', {
    has: page.locator('.jp-Epi-title', { hasText: text })
  });
  await expect(card).toBeVisible({ timeout: 60000 });
  return card;
}

function column(page: IJupyterLabPageFixture, name: string): Locator {
  return page.locator('.jp-Epi-contents .jp-Epi-column').filter({
    has: page.locator('.jp-Epi-item-name', { hasText: new RegExp(`^${name}$`) })
  });
}

/** An HTML5 drag. Chromium starts a drag only when the mouse moves in steps. */
async function drag(
  page: IJupyterLabPageFixture,
  source: Locator,
  target: Locator
): Promise<void> {
  await target.scrollIntoViewIfNeeded();
  const from = (await source.boundingBox())!;
  const to = (await target.boundingBox())!;
  await page.mouse.move(from.x + 20, from.y + from.height / 2);
  await page.mouse.down();
  await page.mouse.move(from.x + 40, from.y + from.height / 2 + 5, {
    steps: 5
  });
  await page.mouse.move(to.x + to.width / 2, to.y + to.height / 2, {
    steps: 10
  });
  await page.mouse.up();
}

test.beforeEach(async ({ page }) => {
  await page.sidebar.openTab('epi-exploration');
});

test('offers in Worth asking next whether a lane is confounded with the species that a cell compares', async ({
  page,
  tmpPath
}) => {
  const file = `${tmpPath}/lanes.ipynb`;
  await newNotebook(page, file, SAMPLES);
  await openAndRun(page, file);
  const step = nextSteps(page).filter({
    hasText: 'Is lane confounded with species?'
  });
  await expect(step).toBeVisible({ timeout: 60000 });
  await expect(step.locator('.jp-Epi-next-why')).toContainText(
    'lane names a batch, and the analysis compares species'
  );
});

test('answers whether a lane is confounded with the species with the lanes that hold one species only', async ({
  page,
  tmpPath
}) => {
  const file = `${tmpPath}/lanes.ipynb`;
  await newNotebook(page, file, SAMPLES);
  await openAndRun(page, file);
  const card = await askNext(page, 'Is lane confounded with species?');
  await expect(card).toContainText(
    '4 of 5 levels of lane hold one species only.',
    { timeout: 60000 }
  );
  await expect(card).toContainText(
    'lane L3 holds both human and mouse: compare the groups inside it.'
  );
});

test('asks first whether a lane is confounded with the species when the lane is dropped onto the species', async ({
  page,
  tmpPath
}) => {
  const file = `${tmpPath}/lanes.ipynb`;
  await newNotebook(page, file, SAMPLES);
  await openAndRun(page, file);
  const frame = page.locator('.jp-Epi-variable[data-variable="samples"]');
  await expect(frame).toBeVisible({ timeout: 60000 });
  await frame.click();
  await expect(column(page, 'lane')).toBeVisible();
  await drag(page, column(page, 'lane'), column(page, 'species'));
  await expect(
    page.locator('.jp-Epi-popover .jp-Epi-option .jp-Epi-option-text').first()
  ).toHaveText('Is lane confounded with species?');
});

test('offers in Worth asking next whether the main variation of a table of samples follows their order', async ({
  page,
  tmpPath
}) => {
  const file = `${tmpPath}/order.ipynb`;
  await newNotebook(page, file, TABLE);
  await openAndRun(page, file);
  const step = nextSteps(page).filter({
    hasText: 'Does the main variation follow the order of the samples?'
  });
  await expect(step).toBeVisible({ timeout: 60000 });
  await expect(step.locator('.jp-Epi-next-why')).toContainText(
    'percent holds 100 samples as columns, listed in sheet'
  );
});

test('answers whether the main variation follows the order of the samples with the place where the profile shifts most', async ({
  page,
  tmpPath
}) => {
  const file = `${tmpPath}/order.ipynb`;
  await newNotebook(page, file, TABLE);
  await openAndRun(page, file);
  const card = await askNext(
    page,
    'Does the main variation follow the order of the samples?'
  );
  await expect(card).toContainText(
    'The profile shifts most after sample 40 of 100, S040:',
    { timeout: 60000 }
  );
});

test('offers the order of mice numbered by MouseID where it offered how MouseID relates to the outcome', async ({
  page,
  tmpPath
}) => {
  const file = `${tmpPath}/mice.ipynb`;
  await newNotebook(page, file, MICE);
  await openAndRun(page, file);
  const step = nextSteps(page).filter({
    hasText: 'Does the main variation follow the order of the samples?'
  });
  await expect(step).toBeVisible({ timeout: 60000 });
  await expect(step.locator('.jp-Epi-next-why')).toContainText(
    'mice numbers its 60 rows by MouseID, 1 to 30'
  );
  // The outcome's associations are listed by now: the other columns get theirs.
  await expect(
    nextSteps(page)
      .filter({ hasText: /relate to MB_buried\?/ })
      .first()
  ).toBeVisible();
  await expect(
    nextSteps(page).filter({ hasText: 'How does MouseID relate to' })
  ).toHaveCount(0);
});

test('shows the layout of a figure after the other chips of its card', async ({
  page,
  tmpPath
}) => {
  const file = `${tmpPath}/figure.ipynb`;
  await newNotebook(page, file, FIGURE);
  await openAndRun(page, file);
  await expect(
    page.locator('[data-cell-id="cell-0"] .jp-Epi-chip code')
  ).toHaveText(['MIN_READS 100', 'nrows 2', 'ncols 1', 'sharex True'], {
    timeout: 120000
  });
});

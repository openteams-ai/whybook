/**
 * The batch rule, the order rule, the order of the chips, the rule of a date
 * code inside sample IDs, the survey rule, the rule of repeated units, the
 * answer of crossed or nested and the question of how a column relates to
 * the outcome (design iterations 1.163 to 1.165, 1.170 to 1.173 and 1.176),
 * from published analyses that the owner opened in Whybook with no model.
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
 * - Lists of sample IDs with a date inside, one list per group as in
 *   PanSeer, ask whether the date code is confounded with the groups, and
 *   the answer names the groups that share no code.
 * - A model fitted without the weights of a survey asks whether the weights
 *   change it, and the answer names the term whose p-value crosses 0.05.
 * - Mice of 8 donors, each donor with one diagnosis, modelled row by row,
 *   ask whether the rows repeat the same donor (design iteration 1.172),
 *   and the answer fits the model again on the means of each donor.
 * - The donor dropped onto the diagnosis answers whether the donor is
 *   nested within the diagnosis with no model (design iteration 1.173).
 * - A panel of states over years, whose loops leave frames with its columns,
 *   one of them with no row, as in the Brazil fires notebook, asks once how
 *   a column that no cell uses relates to the outcome, and the answer fits
 *   the frame that the loop of models reads.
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

/** Lists of IDs of three groups, as in PanSeer: post samples share the code 181205 with healthy samples, and pre samples share none. */
const ID_LISTS = [
  'healthy_samples = [f"TSH-PL{d}{i:03d}" for d, n in [("180316", 20), ("181205", 30)] for i in range(1, n + 1)]\npost_samples = [f"TSH-PL{d}{i:03d}" for d, n in [("180510", 25), ("181205", 5)] for i in range(101, 101 + n)]\npre_samples = [f"TSH-PL180513{i:03d}" for i in range(1, 26)]',
  'negative_leavein = healthy_samples[:25]\nlen(negative_leavein)'
];

/** 1,000 respondents of a survey that samples group b ten times as often as its share, and a model of y fitted without the weights. */
const SURVEY = [
  'import numpy as np\nimport pandas as pd\n\nrng = np.random.default_rng(1)\ngroup = rng.choice(["a", "b"], size=1000, p=[0.3, 0.7])\nx = rng.normal(size=1000)\nslope = np.where(group == "a", 0.0, 0.4)\ndf = pd.DataFrame({"y": (rng.random(1000) < 1 / (1 + np.exp(-(slope * x - 1)))).astype(int), "x": x, "group": group})\ndf["_LLCPWT"] = np.where(group == "a", 2000.0, 200.0) * rng.uniform(0.5, 2.0, 1000)\ndf["_STSTR"] = rng.integers(1, 21, 1000)\ndf["_PSU"] = df["_STSTR"] * 100 + rng.integers(1, 6, 1000)\ndf.shape',
  'import statsmodels.formula.api as smf\n\nmodel = smf.logit("y ~ x", data=df).fit(disp=0)\nmodel.params'
];

/** 96 mice of 8 donors, 12 each, and a model of marbles buried that counts each mouse: each donor has one diagnosis. */
const DONORS = [
  'import numpy as np\nimport pandas as pd\nimport statsmodels.formula.api as smf\n\nrng = np.random.default_rng(14)\ndonors = pd.DataFrame({"Donor": [f"D{i}" for i in range(1, 9)], "ASD_diagnosis": ["ASD"] * 5 + ["NT"] * 3})\nmice = donors.loc[donors.index.repeat(12)].reset_index(drop=True)\nlevel = {donor: rng.normal(0, 1.5) for donor in donors["Donor"]}\nmice["MB_buried"] = 8 + mice["Donor"].map(level) + rng.normal(0, 2, len(mice))\nmice.shape',
  'marbles = smf.ols("MB_buried ~ ASD_diagnosis", data=mice).fit()\nmarbles.params'
];

/**
 * 12 states over 12 years, as in the Brazil fires notebook: a loop over the
 * states and their total leaves match with the panel's columns and no row,
 * and a loop of models fits d and a subset of it.
 */
const PANEL = [
  'import numpy as np\nimport pandas as pd\n\nrng = np.random.default_rng(3)\nyears = np.tile(np.arange(2013, 2025), 12)\nd = pd.DataFrame({"state": np.repeat([f"S{i:02d}" for i in range(12)], 12), "year": years, "fires": rng.poisson(300, 144), "hosp": rng.poisson(1000, 144), "post2021": (years >= 2021).astype(int)})\n# The rows of each state, then the total, which matches no state.\nfor row in [*d["state"].unique(), "Total"]:\n    match = d[d["state"] == row]\nlen(match)',
  'import statsmodels.formula.api as smf\n\nforms = ["hosp ~ fires + C(state)", "hosp ~ fires + C(state) + C(year)"]\nfor label, sub, formula in [(str(i), d, f) for i, f in enumerate(forms)] + [("early", d[d["year"] <= 2019], forms[0])]:\n    fit = smf.ols(formula, sub).fit()\nfit.params["fires"]'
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

test('offers in Worth asking next whether a date code in lists of sample IDs is confounded with the groups', async ({
  page,
  tmpPath
}) => {
  const file = `${tmpPath}/ids.ipynb`;
  await newNotebook(page, file, ID_LISTS);
  await openAndRun(page, file);
  const step = nextSteps(page).filter({
    hasText: 'Is the date code in the sample IDs confounded with the groups?'
  });
  await expect(step).toBeVisible({ timeout: 60000 });
  await expect(step.locator('.jp-Epi-next-why')).toContainText(
    'the 105 IDs of healthy_samples, post_samples and pre_samples hold 4 dates of 6 digits'
  );
});

test('answers whether a date code in the sample IDs is confounded with the groups with the groups that share no code', async ({
  page,
  tmpPath
}) => {
  const file = `${tmpPath}/ids.ipynb`;
  await newNotebook(page, file, ID_LISTS);
  await openAndRun(page, file);
  const card = await askNext(
    page,
    'Is the date code in the sample IDs confounded with the groups?'
  );
  await expect(card).toContainText(
    '5 post samples share code 181205 with 30 healthy samples.',
    { timeout: 60000 }
  );
  await expect(card).toContainText(
    'No pre sample shares a code with any healthy sample.'
  );
});

test('offers in Worth asking next whether a model fitted without the survey weights changes with them', async ({
  page,
  tmpPath
}) => {
  const file = `${tmpPath}/survey.ipynb`;
  await newNotebook(page, file, SURVEY);
  await openAndRun(page, file);
  const step = nextSteps(page).filter({
    hasText: 'Does model change with the survey weights of df?'
  });
  await expect(step).toBeVisible({ timeout: 60000 });
  await expect(step.locator('.jp-Epi-next-why')).toContainText(
    'df holds the survey weight _LLCPWT, the strata _STSTR and the PSUs _PSU, and [2] fits model without them'
  );
});

test('answers whether a model changes with the survey weights with the term whose p-value crosses 0.05', async ({
  page,
  tmpPath
}) => {
  const file = `${tmpPath}/survey.ipynb`;
  await newNotebook(page, file, SURVEY);
  await openAndRun(page, file);
  const card = await askNext(
    page,
    'Does model change with the survey weights of df?'
  );
  await expect(card).toContainText(
    'x: 0.2857 (p < 0.001) as fitted, and 0.003014 (SE 0.1147, p = 0.98) with the design.',
    { timeout: 60000 }
  );
});

test('offers in Worth asking next whether the rows of mice repeat the same donor', async ({
  page,
  tmpPath
}) => {
  const file = `${tmpPath}/donors.ipynb`;
  await newNotebook(page, file, DONORS);
  await openAndRun(page, file);
  const step = nextSteps(page).filter({
    hasText: 'Do the rows of mice repeat the same Donor?'
  });
  await expect(step).toBeVisible({ timeout: 60000 });
  await expect(step.locator('.jp-Epi-next-why')).toContainText(
    '8 Donors hold the 96 rows of mice, each with one ASD_diagnosis, and [2] fits a model row by row'
  );
});

test('answers whether the rows of mice repeat the same donor with the model on the means of each donor', async ({
  page,
  tmpPath
}) => {
  const file = `${tmpPath}/donors.ipynb`;
  await newNotebook(page, file, DONORS);
  await openAndRun(page, file);
  const card = await askNext(
    page,
    'Do the rows of mice repeat the same Donor?'
  );
  await expect(card).toContainText('Each Donor has one ASD_diagnosis.', {
    timeout: 60000
  });
  await expect(card).toContainText(
    'ASD_diagnosis[T.NT]: 1.998 (p < 0.001) on the rows, and 1.998 (p = 0.16) on the means.'
  );
});

test('answers whether the donor is nested within the diagnosis when the donor is dropped onto it', async ({
  page,
  tmpPath
}) => {
  const file = `${tmpPath}/nesting.ipynb`;
  await newNotebook(page, file, DONORS);
  await openAndRun(page, file);
  const frame = page.locator('.jp-Epi-variable[data-variable="mice"]');
  await expect(frame).toBeVisible({ timeout: 60000 });
  await frame.click();
  await expect(column(page, 'Donor')).toBeVisible();
  await drag(page, column(page, 'Donor'), column(page, 'ASD_diagnosis'));
  const text = 'Is Donor nested within ASD_diagnosis, or are they crossed?';
  await page
    .locator('.jp-Epi-popover .jp-Epi-option', { hasText: text })
    .click();
  const card = page.locator('.jp-Epi-bench .jp-Epi-cell', {
    has: page.locator('.jp-Epi-title', { hasText: text })
  });
  await expect(card).toContainText(
    'Each of the 8 levels of Donor sits in one level of ASD_diagnosis: Donor is nested in ASD_diagnosis.',
    { timeout: 60000 }
  );
});

test('offers once how a column relates to the outcome when several frames hold the column', async ({
  page,
  tmpPath
}) => {
  const file = `${tmpPath}/panel.ipynb`;
  await newNotebook(page, file, PANEL);
  await openAndRun(page, file);
  const text = 'How does post2021 relate to hosp?';
  await expect(nextSteps(page).filter({ hasText: text }).first()).toBeVisible({
    timeout: 60000
  });
  // The listing holds sub, the last frame of the loop of models, by now.
  await expect(
    page.locator('.jp-Epi-variable[data-variable="sub"]')
  ).toBeVisible({ timeout: 60000 });
  await expect(nextSteps(page).filter({ hasText: text })).toHaveCount(1);
});

test('answers how a column relates to the outcome with a fit on the frame that the models read', async ({
  page,
  tmpPath
}) => {
  const file = `${tmpPath}/panel.ipynb`;
  await newNotebook(page, file, PANEL);
  await openAndRun(page, file);
  const card = await askNext(page, 'How does post2021 relate to hosp?');
  // Only a fit with rows has coefficients: a fit on match stops with a ValueError.
  await expect(card).toContainText('Intercept', { timeout: 60000 });
});

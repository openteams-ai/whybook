/**
 * A review of the notebook by an agent, in the Check-up (design iteration
 * 1.179): "Which choices change the results?" makes a notebook beside the
 * first through JupyterLab's commands, with the same kernel, and runs its
 * checks there. The findings show in the Check-up, each with the number
 * under both choices and a link to the cell that prints it.
 *
 * No model runs: each test answers the agent's routes itself, with the tool
 * calls that a model would make.
 */
import type { IJupyterLabPageFixture } from '@jupyterlab/galata';
import { galata } from '@jupyterlab/galata';
import type { Locator } from '@playwright/test';

import { expect, test } from './fixtures';

// Each test starts two Python kernels.
test.describe.configure({ timeout: 180000 });

test.use({
  mockSettings: {
    ...galata.DEFAULT_SETTINGS,
    'whybook:checkup': { enabled: true }
  }
});

const REVIEW = 'visits.review.ipynb';

/** A notebook whose [2] prints the mean pain, 1.25, with an outlier in it. */
const NOTEBOOK = {
  cells: [
    {
      cell_type: 'markdown',
      id: 'title',
      metadata: {},
      source: '# Visits'
    },
    ...[
      'import pandas as pd\nvisits = pd.DataFrame({"pain": [0.5, 0.25, 0.75, 3.5]})',
      'print(round(visits.pain.mean(), 4))'
    ].map((source, index) => ({
      cell_type: 'code',
      execution_count: null,
      id: `cell-${index}`,
      metadata: {},
      outputs: [],
      source
    }))
  ],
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

const TOOLS = [
  {
    name: 'new_notebook',
    input: { kernel: 'python3', name: REVIEW, why: 'the checks' }
  },
  {
    name: 'run_cell',
    input: {
      notebook: REVIEW,
      title: 'Median pain',
      code: 'import pandas as pd\nprint(pd.Series([0.5, 0.25, 0.75, 3.5]).median())',
      why: 'one patient has a pain of 3.5'
    }
  }
];

const FINDING = {
  question: 'Does the typical pain depend on one patient?',
  cell: '[2]',
  choice: 'The mean of all patients',
  other: 'The median',
  estimate: 'typical pain',
  first: { cell: '[2]', value: '1.25' },
  first_in: 'analyst',
  second: { cell: '[1]', value: '0.625' },
  verdict: 'changes',
  why: 'One patient doubles the mean.'
};

async function openInWhybook(
  page: IJupyterLabPageFixture,
  path: string
): Promise<void> {
  // The command gives the widget, which a page cannot pass to the test.
  await page.evaluate(async path => {
    await (window as any).jupyterapp.commands.execute('docmanager:open', {
      path,
      factory: 'Whybook'
    });
  }, path);
  // Run all runs no cell before the kernel starts.
  await page.waitForFunction(
    path => {
      const context = (window as any).jupyterapp.shell.currentWidget?.context;
      return (
        context?.path === path &&
        context.sessionContext?.session?.kernel?.status === 'idle'
      );
    },
    path,
    { timeout: 120000 }
  );
}

/** The notebook in Whybook after Run all, with a model that reviews it on Ask, and the card of the review. */
async function reviewed(
  page: IJupyterLabPageFixture,
  file: string
): Promise<Locator> {
  await page.route(/\/whybook\/status/, async route => {
    const response = await route.fetch();
    const status = await response.json();
    await route.fulfill({
      response,
      json: { ...status, claude_available: true }
    });
  });
  await page.route(/\/whybook\/agent(\?.*)?$/, route =>
    route.fulfill({
      status: 200,
      contentType: 'application/x-ndjson',
      body: [
        { type: 'started', run: 'r1', keep_local: false, elapsed: 0 },
        ...TOOLS.map((tool, index) => ({
          type: 'tool',
          run: 'r1',
          call: `c${index}`,
          ...tool
        })),
        {
          type: 'result',
          answer:
            'The mean in [2] depends on one patient, as Review [1] shows.',
          cells: [],
          follow_up: [],
          model: 'fake/model',
          cost_usd: 0.01,
          elapsed: 12,
          findings: [FINDING]
        }
      ]
        .map(event => JSON.stringify(event) + '\n')
        .join('')
    })
  );
  await page.route(/\/whybook\/agent\/result/, route =>
    route.fulfill({ status: 200, json: { ok: true } })
  );
  await page.contents.uploadContent(JSON.stringify(NOTEBOOK), 'text', file);
  await openInWhybook(page, file);
  await page.locator('.jp-Epi-runall').click();
  await expect(
    page.locator('.jp-Epi-bench .jp-Epi-cell[data-cell-id="cell-1"]')
  ).toContainText('1.25', { timeout: 60000 });
  const section = page.locator('.jp-Epi-exploration .jp-Epi-checkup');
  await section.locator('.jp-Epi-checkup-head').click();
  const card = section.locator('.jp-Epi-checkup-question', {
    hasText: 'Which choices change the results?'
  });
  await card.getByRole('button', { name: 'Ask', exact: true }).click();
  await expect(card.locator('.jp-Epi-review-finding')).toHaveCount(1, {
    timeout: 60000
  });
  return card;
}

test('shows the number under both choices, and leaves the cells of the notebook as they are', async ({
  page,
  tmpPath
}) => {
  const card = await reviewed(page, `${tmpPath}/visits.ipynb`);
  await expect(card.locator('.jp-Epi-review-sides tr')).toHaveText([
    'Now1.25 [2]The mean of all patients',
    'Instead0.625 Review [1]The median'
  ]);
  await expect(card.locator('.jp-Epi-review-unchecked')).toHaveCount(0);
  await expect(page.locator('.jp-Epi-bench:visible .jp-Epi-cell')).toHaveCount(
    2
  );
});

test("opens the review's notebook at the cell that prints a number", async ({
  page,
  tmpPath
}) => {
  const card = await reviewed(page, `${tmpPath}/visits.ipynb`);
  await card
    .locator('.jp-Epi-review-sides')
    .getByRole('button', { name: 'Review [1]' })
    .click();
  await expect
    .poll(() =>
      page.evaluate(
        () => (window as any).jupyterapp.shell.currentWidget?.context?.path
      )
    )
    .toBe(`${tmpPath}/${REVIEW}`);
  const view = page.locator('.jp-Epi-bench:visible');
  await expect(view.locator('.jp-Epi-cell')).toContainText('0.625');
  await expect(
    view.locator('.jp-Epi-note', { hasText: 'Findings.' })
  ).toContainText('typical pain 0.625 (Review [1])');
});

test('keeps the findings when the notebook opens again', async ({
  page,
  tmpPath
}) => {
  const file = `${tmpPath}/visits.ipynb`;
  await reviewed(page, file);
  await page.evaluate(async () => {
    const { commands } = (window as any).jupyterapp;
    await commands.execute('docmanager:save');
    await commands.execute('application:close');
  });
  await openInWhybook(page, file);
  const section = page.locator('.jp-Epi-exploration .jp-Epi-checkup');
  const head = section.locator('.jp-Epi-checkup-head');
  await head.waitFor();
  if ((await head.getAttribute('aria-expanded')) === 'false') {
    await head.click();
  }
  await expect(section.locator('.jp-Epi-review-finding')).toContainText(
    'Does the typical pain depend on one patient?'
  );
});

test("removes the review's notebook and its findings", async ({
  page,
  tmpPath
}) => {
  const card = await reviewed(page, `${tmpPath}/visits.ipynb`);
  await page
    .locator('.jp-Epi-bench:visible .jp-Epi-agentrun .jp-Epi-link', {
      hasText: 'Remove its'
    })
    .click();
  await expect(card.locator('.jp-Epi-review-finding')).toHaveCount(0);
  await expect(page.locator('.lm-TabBar-tab', { hasText: REVIEW })).toHaveCount(
    0
  );
});

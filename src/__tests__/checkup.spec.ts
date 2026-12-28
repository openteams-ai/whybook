/**
 * The check-up of a notebook, a prototype of design iterations 1.67 to
 * 1.70 (src/model/checkup.ts): the rules of each group, the note of the
 * folded section, the run times from the kernel's messages
 * (src/model/runtimes.ts), and the table of other libraries
 * (src/model/libraries.ts). No kernel starts and no model is called.
 */
import './fakes/quiet';

import type { ICodeCellModel } from '@jupyterlab/cells';
import { NotebookModel } from '@jupyterlab/notebook';
import { Signal } from '@lumino/signaling';

import schema from '../../schema/checkup.json';
import type { ICheckupCell } from '../model/checkup';
import {
  Checkup,
  checkupFindings,
  checkupMeta,
  checkupNote,
  checkupSettings,
  fitsInLoop,
  gapFindings,
  parameterNames,
  pythonsDiffer,
  reproduceFindings,
  reviewDepthOf,
  reviewFindings,
  runSeconds,
  speedFindings,
  unseeded
} from '../model/checkup';
import {
  cellAlternatives,
  compareLabel,
  compareOption,
  compareWhy
} from '../model/libraries';
import { storedAnalysis } from '../model/restore';
import { RunTimes, recordedSeconds } from '../model/runtimes';
import type { IDecision, IRowChange } from '../tokens';
import { benchModel } from './fakes/bench-fake';

/** A code cell as the rules read it. */
function cell(
  id: string,
  count: number | null,
  source: string,
  analysis: {
    defs?: string[];
    uses?: string[];
    formulas?: string[];
    rows?: IRowChange[];
  } | null = {},
  extra: Partial<ICheckupCell> = {}
): ICheckupCell {
  return {
    id,
    label: count === null ? '[ ]' : `[${count}]`,
    title: `Cell ${id}`,
    source,
    count,
    analysis: analysis
      ? {
          defs: analysis.defs ?? [],
          uses: analysis.uses ?? [],
          formulas: analysis.formulas ?? [],
          rows: analysis.rows
        }
      : null,
    decisions: [],
    branchOf: null,
    chosen: [],
    question: null,
    ...extra
  };
}

/** An inner join of a table `a` that loses some of its rows. */
const LOST: IRowChange = {
  line: 1,
  col: 11,
  code: 'merge',
  kind: 'lost',
  frame: 'a',
  rows: 122779,
  out: 121392,
  followed: 122779,
  gone: 1387,
  repeated: 0
};

const never = () => null;

describe('Does it run from the top?', () => {
  it('names a cell that uses what only a cell below it makes', () => {
    const { findings } = reproduceFindings(
      [
        cell('a', 1, 'weekly.head()', { uses: ['weekly'] }),
        cell('b', 2, 'weekly = diary.copy()', {
          defs: ['weekly'],
          uses: ['diary']
        }),
        cell('c', 3, 'diary = load()', { defs: ['diary'] })
      ],
      never
    );
    expect(findings.map(finding => finding.text)).toEqual([
      '[1] uses weekly, which only [2] makes, below it.',
      '[2] uses diary, which only [3] makes, below it.'
    ]);
    expect(findings[0].cellId).toBe('a');
  });

  it('names a cell that uses what no cell makes', () => {
    const { findings } = reproduceFindings(
      [cell('a', 1, 'old_df.describe()', { uses: ['old_df'] })],
      never
    );
    expect(findings.map(finding => finding.text)).toEqual([
      '[1] uses old_df, which no cell makes: the kernel keeps it from code that is gone.'
    ]);
  });

  it('says nothing of a name that no cell makes when a star import or %run can make it', () => {
    for (const maker of [
      'from pylab import *',
      '%run setup.py',
      'exec(open("setup.py").read())'
    ]) {
      const { findings } = reproduceFindings(
        [
          cell('a', 1, maker, { defs: [] }),
          cell('b', 2, 'np.mean(x)', { uses: ['np', 'x'] })
        ],
        never
      );
      expect(findings).toEqual([]);
    }
  });

  it("leaves out IPython's names, private names and the parameters of the cell's lambdas and functions", () => {
    const source =
      'df = data.assign(month=lambda d: d["week"] / 4)\ndef scale(x, factor=2):\n    return x * factor\nIn[1]';
    expect([...parameterNames(source)].sort()).toEqual(['d', 'factor', 'x']);
    const { findings, note } = reproduceFindings(
      [
        cell('a', 1, source, {
          defs: ['df', 'scale'],
          uses: ['data', 'd', 'x', 'factor', 'In', '_temp']
        }),
        cell('b', 2, 'data = 1\nd = 2\nx = 3', { defs: ['data', 'd', 'x'] })
      ],
      never
    );
    expect(findings.map(finding => finding.text)).toEqual([
      '[1] uses data, which only [2] makes, below it.'
    ]);
    expect(note).toBeNull();
  });

  it('names a cell that ran after cells below it, and leaves branches out', () => {
    const { findings } = reproduceFindings(
      [
        cell('a', 5, 'a = 1', { defs: ['a'] }),
        cell('b', 2, 'b = 1', { defs: ['b'] }),
        cell('b2', 9, 'b2 = 1', { defs: ['b2'] }, { branchOf: 'b' }),
        cell('c', 3, 'c = 1', { defs: ['c'] })
      ],
      never
    );
    expect(findings.map(finding => finding.text)).toEqual([
      '[5] ran after [2] and [3], which are below it.'
    ]);
  });

  it('counts the cells past three in one line', () => {
    const cells = [8, 1, 7, 2, 6, 3, 5, 4].map((count, index) =>
      cell(`c${index}`, count, `x${index} = 1`, { defs: [`x${index}`] })
    );
    const { findings } = reproduceFindings(cells, never);
    expect(findings.map(finding => finding.text)).toEqual([
      '[8] ran after 7 cells below it, such as [1].',
      '[7] ran after 5 cells below it, such as [2].',
      '[6] ran after 3 cells below it, such as [3].',
      '1 more cell ran after cells below it.'
    ]);
    expect(findings[3].cellId).toBeNull();
  });

  it('names a cell whose code changed after the run that the view saw', () => {
    const { findings } = reproduceFindings(
      [cell('a', 4, 'fit = model(data, alpha=0.1)', { defs: ['fit'] })],
      count => (count === 4 ? 'fit = model(data)' : null)
    );
    expect(findings.map(finding => finding.text)).toEqual([
      '[4] changed after it ran: its outputs come from older code.'
    ]);
  });

  it('names a cell that has not run, once another cell has', () => {
    const cells = [
      cell('a', 1, 'a = 1', { defs: ['a'] }),
      cell('b', null, 'b = a + 1', { defs: ['b'] }),
      cell('c', null, '   ', null)
    ];
    expect(
      reproduceFindings(cells, never).findings.map(finding => finding.text)
    ).toEqual([
      '“Cell b” has not run: a run from the top runs it for the first time.'
    ]);
    const fresh = cells.map(item => ({ ...item, count: null, label: '[ ]' }));
    expect(reproduceFindings(fresh, never).findings).toEqual([]);
  });

  it('says what it checked when it found nothing, and why it cannot tell without the analysis', () => {
    expect(
      reproduceFindings(
        [
          cell('a', 1, 'a = 1', { defs: ['a'] }),
          cell('b', 2, 'b = a', { defs: ['b'], uses: ['a'] })
        ],
        never
      ).note
    ).toBe(
      'Each cell uses only names that cells above it make, and the cells ran in the order they stand.'
    );
    expect(reproduceFindings([cell('a', 1, 'a = 1', null)], never)).toEqual({
      findings: [],
      note: 'The kernel has not read the cells yet. Run them, and the check-up reads the names that each cell uses.'
    });
    // The counts need no analysis.
    expect(
      reproduceFindings(
        [cell('a', 2, 'a = 1', null), cell('b', 1, 'b = 1', null)],
        never
      ).findings.map(finding => finding.text)
    ).toEqual(['[2] ran after [1], which is below it.']);
  });
});

describe('What makes it slow?', () => {
  const ORDINAL =
    'estimates = []\nfor i in range(40):\n    sample = data.sample(frac=1, replace=True, random_state=i)\n    fit = OrderedModel.from_formula("y ~ x", sample).fit(disp=False)\n    estimates.append(fit.params["x"])\nestimates';

  it('finds a model fitted in a loop, and how many times', () => {
    expect(fitsInLoop(ORDINAL)).toEqual({ times: 40 });
    expect(fitsInLoop('for name in names:\n    model.fit(X, y)')).toEqual({
      times: null
    });
    expect(fitsInLoop('fit = smf.ols("y ~ x", df).fit()')).toBeNull();
    expect(fitsInLoop('for i in range(3):\n    print(i)\nfit(1)')).toBeNull();
  });

  it('gives the total of the last runs, the slowest cell with its share, and the next one', () => {
    const cells = [
      cell('load', 1, 'data = load()'),
      cell(
        'lmm',
        2,
        'fit = smf.mixedlm("y ~ x", data).fit()',
        {},
        {
          title: 'Mixed model'
        }
      ),
      cell('ord', 3, ORDINAL, {}, { label: '[2b]', title: 'Ordinal model' })
    ];
    const seconds = new Map([
      ['load', 1],
      ['lmm', 2],
      ['ord', 8]
    ]);
    const { findings } = speedFindings(cells, seconds);
    expect(findings.map(finding => finding.text)).toEqual([
      'The last runs of the 3 cells took 11 s. [2b] “Ordinal model” took 8.0 s of it (73%). It fits a model 40 times, in a loop.',
      '[2] “Mixed model” took 2.0 s (18%).'
    ]);
    expect(findings[0].cellId).toBe('ord');
  });

  it('says how many cells have a time, and when nothing is slow', () => {
    const cells = [cell('a', 1, 'a = 1'), cell('b', 2, 'b = 2')];
    expect(speedFindings(cells, new Map([['a', 0.04]])).findings[0].text).toBe(
      'The last runs of 1 of the 2 cells took under 0.1 s. Nothing here is slow.'
    );
    expect(speedFindings(cells, new Map())).toEqual({
      findings: [],
      note: 'No run times yet. Whybook times each cell that runs while the notebook is open in it. Run the cells again to time them.'
    });
  });

  it('writes seconds as the check-up gives them', () => {
    expect([0.02, 2.44, 11.4, 72].map(runSeconds)).toEqual([
      'under 0.1 s',
      '2.4 s',
      '11 s',
      '1 min 12 s'
    ]);
  });
});

describe('The review that code can find', () => {
  const MODEL = {
    name: 'lmm_fit',
    kind: 'model' as const,
    type: 'statsmodels.regression.mixed_linear_model.MixedLMResultsWrapper',
    model_class: 'MixedLM'
  };

  it('names a fitted model whose residuals no cell reads', () => {
    const fit = cell(
      'm',
      5,
      'lmm_fit = smf.mixedlm("y ~ x", data, groups="id").fit()\nlmm_fit.summary()',
      { defs: ['lmm_fit'], uses: ['lmm_fit', 'data'] }
    );
    expect(reviewFindings([fit], [MODEL]).map(finding => finding.text)).toEqual(
      ['[5] fits lmm_fit, a mixed model, and no cell reads its residuals.']
    );
    const checked = cell('r', 6, 'sm.qqplot(lmm_fit.resid)', {
      uses: ['lmm_fit']
    });
    expect(reviewFindings([fit, checked], [MODEL])).toEqual([]);
    // A model fitted inside a loop is a step of the loop.
    const looped = cell(
      'l',
      7,
      'for i in range(3):\n    lmm_fit = smf.mixedlm("y ~ x", data).fit()',
      { defs: ['lmm_fit'] }
    );
    expect(reviewFindings([looped], [MODEL])).toEqual([]);
  });

  it('names a model of scikit-learn, which gives no interval for its estimates', () => {
    const fit = cell('c', 3, 'clf = LogisticRegression().fit(X, y)', {
      defs: ['clf']
    });
    expect(
      reviewFindings(
        [fit],
        [
          {
            name: 'clf',
            kind: 'other',
            type: 'sklearn.linear_model._logistic.LogisticRegression'
          }
        ]
      ).map(finding => finding.text)
    ).toEqual([
      "[3] fits clf with scikit-learn's LogisticRegression, which gives no interval for its estimates."
    ]);
  });

  it('names the cell that fits a model of scikit-learn, not a later cell whose loop makes a name of the same text', () => {
    // [11] fits m in a loop, and the
    // comprehension of [12] loops over modules as m.
    const fit = cell(
      'fit',
      11,
      'for k in groups:\n    mu, sd = zfit(X[k]); m = model().fit((X[k] - mu) / sd, y[k])',
      { defs: ['k', 'mu', 'sd', 'm'] }
    );
    const modules = cell(
      'modules',
      12,
      "mod = {f'{m}|{lab}': module_stats(d, gs) for m, gs in MODS.items() for lab, d in pairs}",
      { defs: ['mod', 'm'] }
    );
    expect(
      reviewFindings(
        [fit, modules],
        [
          {
            name: 'm',
            kind: 'other',
            type: 'sklearn.linear_model._logistic.LogisticRegression'
          }
        ]
      ).map(finding => finding.text)
    ).toEqual([
      "[11] fits m with scikit-learn's LogisticRegression, which gives no interval for its estimates."
    ]);
  });

  it('names many tests with no correction, and a test in a loop', () => {
    const tests = [
      cell('a', 1, 'stats.ttest_ind(a, b)\nstats.mannwhitneyu(a, b)'),
      cell('b', 2, 'pg.corr(x, y)')
    ];
    expect(reviewFindings(tests, []).map(finding => finding.text)).toEqual([
      '3 tests in [1] and [2], and no cell corrects their p-values for multiple tests.'
    ]);
    const corrected = [
      ...tests,
      cell('c', 3, 'multipletests(p, method="fdr_bh")')
    ];
    expect(reviewFindings(corrected, [])).toEqual([]);
    const loop = cell(
      'd',
      4,
      'for column in columns:\n    p.append(stats.pearsonr(df[column], df.y)[1])'
    );
    expect(reviewFindings([loop], []).map(finding => finding.text)).toEqual([
      '[4] runs a test in a loop, and no cell corrects the p-values for multiple tests.'
    ]);
    expect(reviewFindings([tests[1]], [])).toEqual([]);
  });

  it('names a step that lost rows, with the question about the default of its call', () => {
    const merge: IDecision = {
      name: 'how',
      value: "'inner'",
      provenance: 'library_default',
      param: 'how',
      function: 'DataFrame.merge',
      calls: [{ line: 1, col: 11 }]
    };
    const findings = reviewFindings(
      [
        cell(
          'w',
          4,
          'weekly = a.merge(b)',
          { rows: [LOST] },
          { decisions: [merge] }
        )
      ],
      []
    );
    expect(findings.map(finding => finding.text)).toEqual([
      '[4], merge on line 1: 122,779 → 121,392 rows. 1,387 of the 122,779 rows of a are gone.'
    ]);
    expect(findings[0].about).toEqual({
      texts: ["Does how = 'inner' change the result of [4]?"]
    });
  });

  it('names fewer rows of one table only for a default of the call', () => {
    const fewer: IRowChange = { ...LOST, code: 'dropna', kind: 'fewer' };
    const source = 'whole = a.dropna()';
    expect(
      reviewFindings([cell('w', 4, source, { rows: [fewer] })], [])
    ).toEqual([]);
    const how: IDecision = {
      name: 'how',
      value: "'any'",
      provenance: 'library_default',
      param: 'how',
      function: 'DataFrame.dropna',
      calls: [{ line: 1, col: 11 }]
    };
    expect(
      reviewFindings(
        [cell('w', 4, source, { rows: [fewer] }, { decisions: [how] })],
        []
      )
    ).toHaveLength(1);
  });

  it('counts the steps past three in one line', () => {
    const rows = [1, 2, 3, 4, 5].map(line => ({ ...LOST, line }));
    const findings = reviewFindings([cell('w', 4, 'joins()', { rows })], []);
    expect(findings).toHaveLength(4);
    expect(findings[3].text).toBe('2 more steps changed the rows of a table.');
  });

  it('names random draws with no seed', () => {
    expect(unseeded('s = df.sample(frac=1, replace=True)', false)).toBe(true);
    expect(
      unseeded('s = df.sample(frac=1, replace=True, random_state=i)', false)
    ).toBe(false);
    expect(unseeded('x = np.random.normal(size=10)', false)).toBe(true);
    expect(unseeded('x = np.random.normal(size=10)', true)).toBe(false);
    expect(
      unseeded('np.random.seed(1)\nx = np.random.normal(size=10)', false)
    ).toBe(false);
    expect(unseeded('rng = np.random.default_rng()', false)).toBe(true);
    expect(
      unseeded('rng = np.random.default_rng(0)\nrng.normal()', false)
    ).toBe(false);
    expect(unseeded('train, test = train_test_split(X, y)', false)).toBe(true);
    expect(
      unseeded(
        'whybook.ribbon(weekly, x="week", ci="bootstrap", n_boot=1000)',
        false
      )
    ).toBe(false);
    const findings = reviewFindings(
      [
        cell('a', 1, 'np.random.seed(0)'),
        cell('b', 2, 'x = np.random.normal(size=5)'),
        cell('c', 3, 'rows = df.sample(5)')
      ],
      []
    );
    expect(findings.map(finding => finding.text)).toEqual([
      '[3] draws random numbers with no seed: another run gives other numbers.'
    ]);
  });

  it('reads no draw in a comment, nor in the definition and the calls of a function of the notebook', () => {
    // [1] seeds its generator, [9] has a comment "bootstrap (patients,
    // within cohort)", and the bootstrap of [10] takes its seed from its
    // default.
    const findings = reviewFindings(
      [
        cell('a', 1, 'rng = np.random.default_rng(20261014)'),
        cell(
          'b',
          9,
          '# ------ bootstrap (patients, within cohort)\nfor _ in range(2000):\n    ia = rng.integers(0, 10, 10)'
        ),
        cell(
          'c',
          10,
          'def bootstrap(y, B=N_BOOT, seed=SEED):\n    rng = np.random.RandomState(seed)\n    return [rng.randint(0, len(y), len(y)) for _ in range(B)]\n\nboot = bootstrap(y)'
        )
      ],
      []
    );
    expect(findings).toEqual([]);
  });
});

describe('What have I forgotten?', () => {
  const MIN_DAYS: IDecision = {
    name: 'MIN_DAYS',
    value: '14',
    provenance: 'defaulted',
    param: 'min_days',
    function: 'drop_sparse',
    source: { file: 'prep.py', line: 31 }
  };

  it('names a frame that no later cell uses', () => {
    const cells = [
      cell('load', 2, 'diary = load()\nolink = load_olink()', {
        defs: ['diary', 'olink']
      }),
      cell('weekly', 3, 'weekly = diary.copy()', {
        defs: ['weekly'],
        uses: ['diary']
      })
    ];
    const frames = ['diary', 'olink', 'weekly'].map(name => ({
      name,
      kind: 'dataframe' as const
    }));
    expect(gapFindings(cells, frames, []).map(finding => finding.text)).toEqual(
      [
        'olink is made in [2], and no later cell uses it.',
        'weekly is made in [3], and no later cell uses it.'
      ]
    );
  });

  it("names a column merged into a model's data and left out of its formula", () => {
    const source =
      'model_data = weekly.merge(patients[["patient_id", "age", "site"]], on="patient_id", how="left")\nlmm_fit = smf.mixedlm("pain_score ~ treatment_arm * month + age", data=model_data, groups="patient_id").fit()';
    const findings = gapFindings(
      [
        cell('lmm', 5, source, {
          defs: ['model_data', 'lmm_fit'],
          uses: ['weekly', 'patients', 'model_data', 'lmm_fit'],
          formulas: ['pain_score ~ treatment_arm * month + age']
        })
      ],
      [],
      []
    );
    expect(findings.map(finding => finding.text)).toEqual([
      'site is merged into model_data in [5], and left out of its formula.'
    ]);
  });

  it("names a constant of the analyst's module that no branch varies", () => {
    const weekly = cell(
      'w',
      4,
      'weekly = drop_sparse(diary)',
      {},
      {
        decisions: [MIN_DAYS]
      }
    );
    expect(gapFindings([weekly], [], []).map(finding => finding.text)).toEqual([
      'MIN_DAYS = 14 of prep.py is never varied.'
    ]);
    const branch = cell(
      'w2',
      9,
      'weekly_if_21 = drop_sparse(diary, min_days=21)',
      {},
      { branchOf: 'w', title: 'What if MIN_DAYS were 21?' }
    );
    expect(gapFindings([weekly, branch], [], [])).toEqual([]);
    const chosen = cell('w3', 10, 'x = 1', {}, { chosen: ['MIN_DAYS'] });
    expect(gapFindings([weekly, chosen], [], [])).toEqual([]);
  });

  it('counts a suggestion put off with Not now as a gap', () => {
    expect(
      gapFindings(
        [],
        [],
        [{ text: "Does how = 'inner' change the result of [4]?", cellId: 'w' }]
      )
    ).toEqual([
      {
        id: "putoff:Does how = 'inner' change the result of [4]?",
        text: "You put off “Does how = 'inner' change the result of [4]?” with Not now.",
        cellId: 'w'
      }
    ]);
  });

  it('leaves out what Worth asking next suggests now, and counts it', () => {
    const weekly = cell(
      'w',
      4,
      'weekly = drop_sparse(diary)\nolink = load()',
      { defs: ['weekly', 'olink'], uses: ['weekly'] },
      { decisions: [MIN_DAYS] }
    );
    const input = {
      cells: [weekly],
      variables: [{ name: 'olink', kind: 'dataframe' as const }],
      codeOf: never,
      seconds: new Map<string, number>(),
      suggested: [] as string[],
      putOff: []
    };
    expect(checkupFindings(input).gaps.map(finding => finding.text)).toEqual([
      'olink is made in [4], and no later cell uses it.',
      'MIN_DAYS = 14 of prep.py is never varied.'
    ]);
    const shown = checkupFindings({
      ...input,
      suggested: [
        'Does MIN_DAYS = 14 change the result of [4]?',
        'Which Cardiometabolic columns of olink track pain_score?'
      ]
    });
    expect(shown.gaps).toEqual([]);
    expect(shown.repeated).toEqual({ review: 0, gaps: 2 });
    // Nothing to say "no gap" about: the gaps are in Worth asking next.
    expect(shown.notes.gaps).toBeUndefined();
    expect(checkupFindings(input).notes.review).toBe(
      'The rules found no point that a reviewer would raise.'
    );
  });
});

describe('The note of the folded section', () => {
  const NOW = Date.parse('2026-09-30T12:00:00Z');
  const quiet = { saved: false, exported: false, python: null };

  it('shows nothing before the first check-up, then its day', () => {
    expect(checkupNote({}, NOW, quiet)).toEqual({
      text: '',
      title: '',
      hint: false
    });
    expect(
      checkupNote({ last: '2026-09-27T09:00:00Z' }, NOW, {
        ...quiet,
        saved: true
      })
    ).toEqual({
      text: 'last on 27 Sep',
      title: 'The last check-up was on 27 Sep.',
      hint: false
    });
    expect(checkupNote({ last: '2025-09-23T09:00:00Z' }, NOW, quiet).text).toBe(
      'last on 23 Sep 2025'
    );
  });

  it('says how many days after seven days and an event, in the same place', () => {
    const last = { last: '2026-09-18T09:00:00Z' };
    expect(checkupNote(last, NOW, quiet).text).toBe('last on 18 Sep');
    expect(checkupNote(last, NOW, { ...quiet, saved: true })).toEqual({
      text: '12 days since the last',
      title: 'You saved the notebook 12 days after its last check-up.',
      hint: true
    });
    expect(checkupNote(last, NOW, { ...quiet, exported: true }).title).toBe(
      'You downloaded or exported the notebook 12 days after its last check-up.'
    );
    expect(
      checkupNote(last, NOW, {
        ...quiet,
        python: { kernel: '3.13.1', notebook: '3.12.13' }
      }).title
    ).toBe(
      'The kernel runs Python 3.13.1, and the notebook was saved with Python 3.12.13.'
    );
  });

  it('compares Pythons by their major and minor versions', () => {
    expect(pythonsDiffer('3.12.13', '3.12.1')).toBe(false);
    expect(pythonsDiffer('3.13.0', '3.12.13')).toBe(true);
    expect(pythonsDiffer('', '3.12.13')).toBe(false);
  });
});

/** A session context whose kernel messages a test sends. */
function fakeSession() {
  const owner = {};
  return {
    iopubMessage: new Signal<any, any>(owner),
    statusChanged: new Signal<any, any>(owner),
    kernelChanged: new Signal<any, any>(owner)
  };
}

/** A kernel message of a request: its type, content and date. */
function message(
  type: string,
  parent: string,
  content: Record<string, unknown>,
  date: string
) {
  return {
    header: { msg_type: type, msg_id: `${type}-${parent}`, date },
    parent_header: { msg_id: parent },
    content,
    channel: 'iopub'
  };
}

describe('Run times from the kernel', () => {
  it("times each run from its input to its idle status, by the kernel's clock", () => {
    const session = fakeSession();
    const times = new RunTimes(session as any);
    let changed = 0;
    times.changed.connect(() => changed++);
    const send = (type: string, parent: string, content: any, at: string) =>
      session.iopubMessage.emit(message(type, parent, content, at));
    send(
      'status',
      'p1',
      { execution_state: 'busy' },
      '2026-09-30T10:00:00.000Z'
    );
    send(
      'execute_input',
      'p1',
      { code: 'fit()', execution_count: 3 },
      '2026-09-30T10:00:00.100Z'
    );
    // A branch in a subshell runs at the same time.
    send(
      'execute_input',
      'p2',
      { code: 'boot()', execution_count: 4 },
      '2026-09-30T10:00:01.000Z'
    );
    send(
      'error',
      'p2',
      { ename: 'ValueError', evalue: 'x', traceback: [] },
      '2026-09-30T10:00:01.500Z'
    );
    send(
      'status',
      'p1',
      { execution_state: 'idle' },
      '2026-09-30T10:00:02.600Z'
    );
    send(
      'status',
      'p2',
      { execution_state: 'idle' },
      '2026-09-30T10:00:03.000Z'
    );
    // A silent request of the view publishes no input: it is no run.
    send(
      'status',
      'p3',
      { execution_state: 'idle' },
      '2026-09-30T10:00:04.000Z'
    );
    expect(times.timeOf('fit()')).toEqual({
      seconds: 2.5,
      count: 3,
      at: Date.parse('2026-09-30T10:00:02.600Z'),
      ok: true
    });
    expect(times.timeOf('boot()')).toMatchObject({ seconds: 2, ok: false });
    expect(times.codeOf(3)).toBe('fit()');
    expect(times.codeOf(4)).toBe('boot()');
    expect(changed).toBe(2);
    // A restart counts from 1 again: the codes of the counts go, the times stay.
    session.statusChanged.emit('restarting');
    expect(times.codeOf(3)).toBeNull();
    expect(times.timeOf('fit()')?.seconds).toBe(2.5);
    times.dispose();
    send(
      'execute_input',
      'p4',
      { code: 'late()', execution_count: 1 },
      '2026-09-30T10:01:00.000Z'
    );
    send(
      'status',
      'p4',
      { execution_state: 'idle' },
      '2026-09-30T10:01:01.000Z'
    );
    expect(times.timeOf('late()')).toBeNull();
  });

  it("reads the times that JupyterLab's recordTiming keeps in a cell", () => {
    const nb = new NotebookModel();
    nb.sharedModel.insertCell(0, { cell_type: 'code', source: 'x = 1' });
    const model = nb.cells.get(0);
    expect(recordedSeconds(model)).toBeNull();
    model.setMetadata('execution', {
      'iopub.execute_input': '2026-09-30T10:00:00.000Z',
      'shell.execute_reply': '2026-09-30T10:00:04.250Z'
    });
    expect(recordedSeconds(model)).toBe(4.25);
  });
});

describe('Another library for a cell', () => {
  const IMPORTS =
    'import pandas as pd\nfrom scipy import stats\nfrom sklearn.linear_model import LogisticRegression';

  it('offers statsmodels for a regression of scikit-learn, and says why', () => {
    const source = 'clf = LogisticRegression().fit(X, y)';
    const [entry, ...rest] = cellAlternatives(source, `${IMPORTS}\n${source}`, {
      statsmodels: '0.15.0',
      sklearn: '1.9.1'
    });
    expect(rest).toEqual([]);
    expect(compareLabel(entry)).toBe('Compare with statsmodels');
    expect(entry.missing).toBe(false);
    expect(compareWhy(entry)).toBe(
      'Logit fits with no penalty and gives standard errors, where LogisticRegression applies an L2 penalty, C = 1.0, which shrinks the estimates'
    );
    expect(compareOption(entry, { id: 'c3', label: '[3]' })).toEqual({
      id: 'library:c3:sklearn:statsmodels',
      text: 'Does `Logit` of statsmodels agree with `LogisticRegression` of sklearn?',
      type: 'model',
      origin: 'library',
      probability: null,
      reasons: [compareWhy(entry)],
      effect: compareWhy(entry),
      placement: { kind: 'branch', cell: 'c3', label: 'branch of [3]' },
      code: null
    });
  });

  it('gathers the tests of a cell under one other library, and says when the kernel lacks it', () => {
    const source = 'stats.ttest_ind(a, b)\nstats.mannwhitneyu(a, b)';
    const entries = cellAlternatives(source, IMPORTS, { scipy: '1.16' });
    expect(entries).toHaveLength(1);
    expect(entries[0].other).toBe('pingouin');
    expect(entries[0].missing).toBe(true);
    expect(compareLabel(entries[0])).toBe(
      'Compare with pingouin, not in this kernel'
    );
    expect(entries[0].alternatives.map(item => item.call)).toEqual([
      'ttest_ind',
      'mannwhitneyu'
    ]);
    expect(compareOption(entries[0], { id: 'c1', label: '[1]' }).text).toBe(
      'Do `ttest` and `mwu` of pingouin agree with `ttest_ind` and `mannwhitneyu` of scipy.stats?'
    );
    // Before the kernel lists its packages, nothing is known to be missing.
    expect(cellAlternatives(source, IMPORTS, null)[0].missing).toBe(false);
  });

  it('offers nothing for a call of another library, a definition, or a series', () => {
    expect(
      cellAlternatives(
        'm = LogisticRegression(x)',
        'from mylib import LogisticRegression',
        {}
      )
    ).toEqual([]);
    expect(
      cellAlternatives('def ttest_ind(a, b):\n    return 0', IMPORTS, {})
    ).toEqual([]);
    expect(cellAlternatives('r = a.corr(b)', IMPORTS, {})).toEqual([]);
    expect(cellAlternatives('m = df.corr()', IMPORTS, {})[0].other).toBe(
      'pingouin'
    );
  });
});

describe('The check-up of a view', () => {
  const NOW = Date.parse('2026-09-30T12:00:00Z');

  afterEach(() => {
    Object.assign(checkupSettings, { reviewDepth: 'thorough', save: null });
  });

  function notebook(extra: Record<string, unknown> = {}) {
    const source = 'olink = load_olink()';
    return {
      cells: [
        {
          cell_type: 'code',
          id: 'load',
          source,
          metadata: {
            whybook: {
              title: 'Load',
              analysis: storedAnalysis(
                {
                  defs: ['olink'],
                  uses: [],
                  formulas: [],
                  columns: {},
                  decisions: [],
                  attachments: []
                },
                source
              )
            }
          },
          execution_count: 2,
          outputs: []
        },
        {
          cell_type: 'code',
          id: 'fit',
          source: 'fit = model()',
          metadata: {},
          execution_count: 3,
          outputs: [
            {
              output_type: 'stream',
              name: 'stdout',
              text: 'coef -0.857\n'
            }
          ]
        }
      ],
      metadata: {
        whybook: {
          variables: [
            { name: 'olink', label: 'olink', kind: 'dataframe', cell: 'load' }
          ],
          ...extra
        }
      },
      nbformat: 4,
      nbformat_minor: 5
    } as any;
  }

  function connected(model: any): void {
    model.status = {
      claude_available: true,
      claude: {
        available: true,
        cli: null,
        credential: null,
        reason: null,
        setup: null,
        priced: true
      },
      local_models: []
    };
  }

  /** The model answers the reviewer's question with one question about a cell. */
  function answered(model: any): void {
    connected(model);
    model.api.reviewQuestions = async (
      _body: unknown,
      onEvent: (event: any) => void
    ) =>
      onEvent({
        type: 'result',
        elapsed: 1,
        model: 'fake-model',
        questions: [
          {
            id: 'review:1',
            text: 'Is olink needed?',
            type: 'descriptive',
            cell: '[2]',
            why: 'No cell reads it.'
          }
        ]
      });
  }

  /** The strip of an answer that came in the view. */
  function strip(id: string, extra: Record<string, unknown> = {}): any {
    return { question: { id }, status: 'done', ...extra };
  }

  it('asks nothing when it opens', () => {
    const { model } = benchModel(notebook());
    const checkup = new Checkup(model, { now: () => NOW });
    const review = jest.fn();
    (model.api as any).reviewQuestions = review;
    expect(checkup.isOpen).toBe(false);
    checkup.open();
    expect(checkup.isOpen).toBe(true);
    expect(review).not.toHaveBeenCalled();
    checkup.dispose();
  });

  it('leaves the notebook unchanged when it opens', () => {
    const { model, nb } = benchModel(notebook());
    const checkup = new Checkup(model, { now: () => NOW });
    const before = JSON.stringify(nb.toJSON());
    nb.dirty = false;
    checkup.open();
    expect(nb.dirty).toBe(false);
    expect(JSON.stringify(nb.toJSON())).toBe(before);
    checkup.dispose();
  });

  it('gives the day of the check-up in its note while the view is open', () => {
    const { model } = benchModel(notebook());
    const checkup = new Checkup(model, { now: () => NOW });
    expect(checkup.note().text).toBe('');
    checkup.open();
    expect(checkup.note().text).toBe('last on 30 Sep');
    checkup.dispose();
  });

  it("keeps the day and what the rules found in the notebook with the reviewer's answer", async () => {
    const { model, nb } = benchModel(notebook());
    answered(model);
    const checkup = new Checkup(model, { now: () => NOW });
    checkup.open();
    await checkup.askReviewer();
    const kept = checkupMeta(nb);
    expect(kept.last).toBe('2026-09-30T12:00:00.000Z');
    expect(kept.found).toContain(
      'olink is made in [2], and no later cell uses it.'
    );
    expect(kept.review?.questions).toHaveLength(1);
    checkup.dispose();
  });

  it.each([
    ["a cell answers a reviewer's question", 'review:1', undefined],
    ["an agent's review ends", 'review:choices', { state: 'done' }],
    ['an agent compares another kernel', 'crosskernel:ir', { state: 'done' }]
  ])('keeps the day in the notebook once %s', (_, id, agent) => {
    const { model, nb } = benchModel(notebook());
    const checkup = new Checkup(model, { now: () => NOW });
    checkup.open();
    const asked = strip(id, { status: 'writing', agent });
    model.strips.set('fit', asked);
    (model.changed as Signal<any, void>).emit();
    expect(checkupMeta(nb)).toEqual({});
    asked.status = 'done';
    (model.changed as Signal<any, void>).emit();
    expect(checkupMeta(nb).last).toBe('2026-09-30T12:00:00.000Z');
    checkup.dispose();
  });

  it.each([
    ['an answer to another question', strip('user:1')],
    [
      'a review that the analyst stopped',
      strip('review:choices', { agent: { state: 'stopped' } })
    ],
    [
      'a run of the history that shows again',
      strip('review:choices', { agent: { state: 'done', past: {} } })
    ]
  ])('leaves the notebook unchanged after %s', (_, other) => {
    const { model, nb } = benchModel(notebook());
    const checkup = new Checkup(model, { now: () => NOW });
    checkup.open();
    model.strips.set('fit', other);
    (model.changed as Signal<any, void>).emit();
    expect(checkupMeta(nb)).toEqual({});
    checkup.dispose();
  });

  it('leaves the notebook unchanged when it opens after an answer asked from elsewhere', () => {
    const { model, nb } = benchModel(notebook());
    const checkup = new Checkup(model, { now: () => NOW });
    model.strips.set('fit', strip('crosskernel:ir'));
    (model.changed as Signal<any, void>).emit();
    checkup.open();
    (model.changed as Signal<any, void>).emit();
    expect(checkupMeta(nb)).toEqual({});
    checkup.dispose();
  });

  it('keeps the seconds of each cell: the run it saw, then the last check-up with an answer while the code is the same', async () => {
    const { model } = benchModel(notebook());
    answered(model);
    const checkup = new Checkup(model, { now: () => NOW });
    const session = model.sessionContext as any;
    session.iopubMessage.emit(
      message(
        'execute_input',
        'p1',
        { code: 'fit = model()', execution_count: 3 },
        '2026-09-30T10:00:00.000Z'
      )
    );
    session.iopubMessage.emit(
      message(
        'status',
        'p1',
        { execution_state: 'idle' },
        '2026-09-30T10:00:06.000Z'
      )
    );
    expect([...checkup.seconds()]).toEqual([['fit', 6]]);
    checkup.open();
    await checkup.askReviewer();
    checkup.dispose();
    // A new view of the notebook reads the times of the last check-up.
    const again = new Checkup(model, { now: () => NOW });
    expect([...again.seconds()]).toEqual([['fit', 6]]);
    model.cell('fit')!.model.sharedModel.setSource('fit = model(alpha=1)');
    expect([...again.seconds()]).toEqual([]);
    again.dispose();
  });

  it('says why the reviewer cannot ask: no model, or the cap', async () => {
    const { model } = benchModel(
      notebook({ costs: { answers: { usd: 1, n: 1 } }, cost_cap_usd: 0.5 })
    );
    const checkup = new Checkup(model, { now: () => NOW });
    const review = jest.fn();
    (model.api as any).reviewQuestions = review;
    expect(checkup.reviewOff()).toBe(
      'A model would ask as a reviewer, and none answers: the server did not answer.'
    );
    await checkup.askReviewer();
    expect(review).not.toHaveBeenCalled();
    expect(checkup.review.status).toBe('failed');
    connected(model);
    expect(checkup.reviewOff()).toBeNull();
    model.settings.showCost = true;
    expect(checkup.reviewOff()).toBe(
      "A model would ask as a reviewer, and the notebook's AI answers reached its cap."
    );
    checkup.dispose();
  });

  it("asks the model of Cells and answers once, with the cells, their outputs and the rules' findings, and keeps its questions", async () => {
    const { model, nb } = benchModel(notebook());
    connected(model);
    const checkup = new Checkup(model, { now: () => NOW });
    const bodies: any[] = [];
    (model.api as any).reviewQuestions = async (
      body: any,
      onEvent: (event: any) => void
    ) => {
      bodies.push(body);
      onEvent({ type: 'progress', stage: 'thinking', elapsed: 1 });
      expect(checkup.review.status).toBe('asking');
      expect(checkup.review.stage).toBe('thinking');
      onEvent({
        type: 'result',
        elapsed: 2,
        model: 'fake-model',
        questions: [
          {
            id: 'review:1',
            text: 'Does the estimate of fit hold without the outliers?',
            type: 'model',
            cell: '[3]',
            why: 'One patient has extreme pain.'
          },
          {
            id: 'review:2',
            text: 'Is olink needed?',
            type: 'descriptive',
            cell: null,
            why: 'No cell reads it.'
          }
        ]
      });
    };
    await checkup.askReviewer();
    expect(bodies).toHaveLength(1);
    expect(bodies[0].model).toBe('remote');
    expect(bodies[0].cells).toEqual([
      {
        id: 'load',
        label: '[2]',
        title: 'Load',
        code: 'olink = load_olink()',
        outputs: [],
        text: '',
        rows: []
      },
      {
        id: 'fit',
        label: '[3]',
        title: 'fit = model()',
        code: 'fit = model()',
        outputs: ['log'],
        text: 'coef -0.857',
        rows: []
      }
    ]);
    expect(bodies[0].findings).toContain(
      'olink is made in [2], and no later cell uses it.'
    );
    expect(checkup.review.status).toBe('done');
    expect(
      checkup.review.questions.map(option => [
        option.text,
        option.placement?.label ?? null,
        option.origin,
        option.code
      ])
    ).toEqual([
      [
        'Does the estimate of fit hold without the outliers?',
        'new cell after [3]',
        'claude',
        null
      ],
      ['Is olink needed?', null, 'claude', null]
    ]);
    expect(checkupMeta(nb).review?.questions.map(item => item.cell)).toEqual([
      'fit',
      null
    ]);
    // Another view of the notebook shows the kept questions, with no call.
    const again = new Checkup(model, { now: () => NOW });
    expect(again.review.status).toBe('done');
    expect(again.review.questions).toHaveLength(2);
    checkup.dispose();
    again.dispose();
  });

  /** The reviewer's questions, as the notebook keeps them. */
  const KEPT = {
    checkup: {
      review: {
        at: '2026-09-30T11:00:00.000Z',
        by: null,
        questions: [
          {
            id: 'review:1',
            text: 'Is olink needed?',
            type: 'descriptive',
            cell: 'load',
            why: 'No cell reads it.'
          }
        ]
      }
    }
  };

  it("shows the reviewer's questions that the notebook keeps when its file loads after its tab opens", () => {
    const { model, nb } = benchModel([], { loading: true });
    const checkup = new Checkup(model, { now: () => NOW });
    expect(checkup.review.questions).toEqual([]);
    nb.fromJSON(notebook(KEPT));
    expect(checkup.review.questions.map(option => option.text)).toEqual([
      'Is olink needed?'
    ]);
    checkup.dispose();
  });

  it("still shows the reviewer's earlier questions after a repeated call failed", async () => {
    const { model } = benchModel(notebook(KEPT));
    connected(model);
    const checkup = new Checkup(model, { now: () => NOW });
    (model.api as any).reviewQuestions = async (
      _body: unknown,
      onEvent: (event: any) => void
    ) => onEvent({ type: 'error', message: 'overloaded' });
    await checkup.askReviewer();
    expect(checkup.review.status).toBe('failed');
    expect(checkup.review.questions).toHaveLength(1);
    checkup.dispose();
  });

  /** What the reviewer reads of a notebook whose code cells all hold this code and print this text. */
  function reviewed(count: number, source: string, printed: string): any[] {
    const kept = notebook();
    kept.cells = Array.from({ length: count }, (_, index) => ({
      cell_type: 'code',
      id: `cell-${index + 1}`,
      source,
      metadata: {},
      execution_count: index + 1,
      outputs: [{ output_type: 'stream', name: 'stdout', text: printed }]
    }));
    const { model } = benchModel(kept);
    const checkup = new Checkup(model, { now: () => NOW });
    const body = checkup.reviewBody('remote') as any;
    checkup.dispose();
    return body.cells;
  }

  it('gives the reviewer every code cell of a long notebook', () => {
    expect(reviewed(60, 'x = 1', 'one').map(sent => sent.label)).toEqual(
      Array.from({ length: 60 }, (_, index) => `[${index + 1}]`)
    );
  });

  it('gives the reviewer up to 20,000 characters of the code of a cell', () => {
    expect(reviewed(1, 'x'.repeat(25000), '')[0].code).toBe('x'.repeat(20000));
  });

  it('gives the reviewer up to 20,000 characters of what a cell prints', () => {
    expect(reviewed(1, 'x = 1', '1'.repeat(25000))[0].text).toBe(
      '1'.repeat(20000)
    );
  });

  /** The bodies that the reviewer's calls get, each answered with this many questions. */
  function reviewer(model: any, count = 1): any[] {
    const bodies: any[] = [];
    model.api.reviewQuestions = async (
      body: unknown,
      onEvent: (event: any) => void
    ) => {
      bodies.push(body);
      onEvent({
        type: 'result',
        elapsed: 1,
        model: 'fake-model',
        questions: Array.from({ length: count }, (_, index) => ({
          id: `review:${index + 1}`,
          text: `Question ${index + 1}?`,
          type: 'model',
          cell: '[3]',
          why: 'It matters.'
        }))
      });
    };
    return bodies;
  }

  /** A local model, which More questions has for the review too. */
  function local(model: any): void {
    connected(model);
    model.status.local_models = [
      { id: 'small', label: 'Small', available: true, reason: null }
    ];
    model.settings.models = { ...model.settings.models, questions: 'small' };
  }

  it('asks the reviewer at the review depth that the analyst chose', async () => {
    const { model } = benchModel(notebook());
    connected(model);
    const bodies = reviewer(model);
    const checkup = new Checkup(model, { now: () => NOW });
    checkup.setReviewDepth('max');
    await checkup.askReviewer();
    expect(bodies.map(body => body.depth)).toEqual(['max']);
    checkup.dispose();
  });

  it('asks a local reviewer with no review depth', async () => {
    const { model } = benchModel(notebook());
    local(model);
    const bodies = reviewer(model);
    const checkup = new Checkup(model, { now: () => NOW });
    await checkup.askReviewer();
    expect(bodies[0].model).toBe('small');
    expect(bodies[0]).not.toHaveProperty('depth');
    checkup.dispose();
  });

  it('keeps up to 15 questions of the reviewer', async () => {
    const { model, nb } = benchModel(notebook());
    connected(model);
    reviewer(model, 20);
    const checkup = new Checkup(model, { now: () => NOW });
    await checkup.askReviewer();
    expect(
      checkupMeta(nb).review?.questions.map(question => question.text)
    ).toEqual(
      Array.from({ length: 15 }, (_, index) => `Question ${index + 1}?`)
    );
    checkup.dispose();
  });

  it("keeps the review depth with the reviewer's questions", async () => {
    const { model, nb } = benchModel(notebook());
    connected(model);
    reviewer(model);
    const checkup = new Checkup(model, { now: () => NOW });
    checkup.setReviewDepth('quick');
    await checkup.askReviewer();
    expect(checkupMeta(nb).review?.depth).toBe('quick');
    checkup.dispose();
  });

  it("keeps no review depth with a local reviewer's questions", async () => {
    const { model, nb } = benchModel(notebook());
    local(model);
    reviewer(model);
    const checkup = new Checkup(model, { now: () => NOW });
    await checkup.askReviewer();
    expect(checkupMeta(nb).review?.questions).toHaveLength(1);
    expect(checkupMeta(nb).review).not.toHaveProperty('depth');
    checkup.dispose();
  });

  it('keeps a question with the cell that the model read when the cells run again during the call', async () => {
    const { model, nb } = benchModel(notebook());
    connected(model);
    reviewer(model);
    const answer = model.api.reviewQuestions;
    (model.api as any).reviewQuestions = async (body: any, onEvent: any) => {
      // The question is about [3], which is another cell's label now.
      [3, 4].forEach((count, index) => {
        (nb.cells.get(index) as ICodeCellModel).executionCount = count;
      });
      expect(model.codeCells().map(shown => shown.label)).toEqual([
        '[3]',
        '[4]'
      ]);
      await answer.call(model.api, body, onEvent);
    };
    const checkup = new Checkup(model, { now: () => NOW });
    await checkup.askReviewer();
    expect(
      checkupMeta(nb).review?.questions.map(question => question.cell)
    ).toEqual(['fit']);
    checkup.dispose();
  });

  it('saves the review depth that the analyst chose', () => {
    const { model } = benchModel(notebook());
    connected(model);
    const save = jest.fn();
    checkupSettings.save = save;
    const checkup = new Checkup(model, { now: () => NOW });
    checkup.setReviewDepth('max');
    expect(save.mock.calls).toEqual([['reviewDepth', 'max']]);
    checkup.dispose();
  });

  it('does not change the review depth while a call works', async () => {
    const { model } = benchModel(notebook());
    connected(model);
    const save = jest.fn();
    checkupSettings.save = save;
    const checkup = new Checkup(model, { now: () => NOW });
    (model.api as any).reviewQuestions = async () => {
      checkup.setReviewDepth('max');
    };
    await checkup.askReviewer();
    expect(checkup.reviewDepth).toBe('thorough');
    expect(save).not.toHaveBeenCalled();
    checkup.dispose();
  });

  it("keeps the call's review depth with its questions when another view changes the setting", async () => {
    const { model, nb } = benchModel(notebook());
    connected(model);
    reviewer(model);
    const answer = model.api.reviewQuestions;
    (model.api as any).reviewQuestions = async (body: any, onEvent: any) => {
      checkupSettings.reviewDepth = 'quick';
      await answer.call(model.api, body, onEvent);
    };
    const checkup = new Checkup(model, { now: () => NOW });
    await checkup.askReviewer();
    expect(checkupMeta(nb).review?.depth).toBe('thorough');
    checkup.dispose();
  });

  it.each(['deep', '', null, undefined, 3])(
    'reads the saved review depth %p as thorough',
    value => {
      expect(reviewDepthOf(value)).toBe('thorough');
    }
  );

  it('reads each choice of the setting "Review depth" as saved', () => {
    const choices = schema.properties.reviewDepth.oneOf.map(
      choice => choice.const
    );
    expect(choices.map(reviewDepthOf)).toEqual(choices);
  });

  it('has the default of the setting "Review depth" before the settings load', () => {
    expect(checkupSettings.reviewDepth).toBe(
      schema.properties.reviewDepth.default
    );
  });

  it("folds the reviewer's questions after the first ones when the analyst asks again", async () => {
    const { model } = benchModel(notebook());
    connected(model);
    reviewer(model, 15);
    const checkup = new Checkup(model, { now: () => NOW });
    await checkup.askReviewer();
    checkup.toggleReview();
    expect(checkup.isReviewUnfolded).toBe(true);
    await checkup.askReviewer();
    expect(checkup.isReviewUnfolded).toBe(false);
    checkup.dispose();
  });

  it('gives the reviewer the steps that changed the rows with their cell, and not as findings', () => {
    const kept = notebook();
    kept.cells[0].metadata.whybook.analysis.rows = [LOST];
    const { model } = benchModel(kept);
    const checkup = new Checkup(model, { now: () => NOW });
    const line =
      'merge on line 1: 122,779 → 121,392 rows. 1,387 of the 122,779 rows of a are gone.';
    expect(checkup.findings().review.map(finding => finding.text)).toContain(
      `[2], ${line}`
    );
    const body = checkup.reviewBody('remote') as any;
    expect(body.cells.map((cell: any) => cell.rows)).toEqual([[line], []]);
    expect(body.findings.join()).not.toContain('→');
    checkup.dispose();
  });

  it('says how many days after a save seven days or more after the last check-up', () => {
    const { model } = benchModel(
      notebook({ checkup: { last: '2026-09-20T09:00:00Z' } })
    );
    const context = model.context as any;
    context.saveState = new Signal<any, string>({});
    const checkup = new Checkup(model, { now: () => NOW });
    expect(checkup.note().text).toBe('last on 20 Sep');
    context.saveState.emit('completed');
    expect(checkup.note().text).toBe('10 days since the last');
    // A look sets the day again: the hint goes.
    checkup.open();
    expect(checkup.note().text).toBe('last on 30 Sep');
    checkup.dispose();
  });
});

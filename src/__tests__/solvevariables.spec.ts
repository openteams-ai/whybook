/**
 * The variables that the model reads for an answer of one cell
 * (src/model/epimodel.ts): GPT-6 Luna wrote edits and branches with the
 * names of later cells, and the notebook then stopped when it ran from the
 * top (research/model_access/real-answers.md).
 */
import './fakes/quiet';

import type { IVariable } from '../tokens';
import { fakeModel } from './fakes/model-fake';

/** The names that a cell assigns, as the kernel's analysis lists them. */
function analysisOf(source: string) {
  const defs = source
    .split('\n')
    .map(line => /^(\w+)\s*=(?!=)/.exec(line)?.[1])
    .filter((name): name is string => !!name);
  return {
    defs,
    uses: [],
    formulas: [],
    columns: {},
    decisions: [],
    attachments: []
  };
}

function frame(name: string): IVariable {
  return { name, label: name, kind: 'dataframe', rows: 10, columns: [] };
}

/**
 * The names of the variables that the model reads for this placement of the
 * cell weekly, asked with this drop, if any.
 */
function sent(kind: 'edit' | 'branch', ask: unknown = null): string[] {
  const { model } = fakeModel([
    { id: 'load', source: 'diary = load()' },
    { id: 'weekly', source: "weekly = diary.groupby('week').mean()" },
    { id: 'fit', source: 'model_data = weekly.dropna()' },
    { id: 'bills', source: 'bills = model_data.copy()' }
  ]);
  model.bridge.analysis = (_id: string, source: string) => analysisOf(source);
  // A frame that no cell makes, such as one made in the console.
  model.bridge.snapshot = {
    variables: ['diary', 'weekly', 'model_data', 'bills', 'typed'].map(frame),
    packages: {}
  };
  const target = model.codeCells().find((cell: any) => cell.id === 'weekly');
  const body = model._solveBody(
    { id: 'q', text: 'Add age', type: 'model' },
    { kind, cell: 'weekly', label: '' },
    target,
    ask
  );
  return body.variables.map((variable: IVariable) => variable.name);
}

describe('the variables of an answer of one cell', () => {
  it.each([
    ['an edit', 'edit'],
    ['a branch', 'branch']
  ] as const)(
    'leaves out of %s the names that only later cells make',
    (_placement, kind) => {
      expect(sent(kind)).toEqual(['diary', 'weekly', 'typed']);
    }
  );

  it.each([
    [
      'the frame of a column that the analyst dropped',
      {
        kind: 'drop',
        source: {
          kind: 'column',
          name: "model_data['age']",
          label: 'age',
          parent: 'model_data'
        },
        target: { cell: 'weekly' }
      }
    ],
    [
      'the names of the cells that the question names',
      { kind: 'cells', cells: ['weekly', 'fit'] }
    ]
  ])('keeps %s', (_names, ask) => {
    expect(sent('branch', ask)).toEqual([
      'diary',
      'weekly',
      'model_data',
      'typed'
    ]);
  });
});

describe('a variable that only a loop assigns', () => {
  // GPT-6 Luna read i, the counter of a bootstrap, as its number of draws.
  function bootstrap() {
    const { model } = fakeModel([
      { id: 'load', source: 'diary = load()' },
      { id: 'boot', source: 'for i in range(40):\n    fit = refit(diary, i)' }
    ]);
    model.bridge.analysis = (id: string, source: string) =>
      id === 'boot'
        ? { ...analysisOf(source), defs: ['fit', 'i'], loops: ['fit', 'i'] }
        : analysisOf(source);
    const boot = model.codeCells().find((cell: any) => cell.id === 'boot');
    return { model, label: boot.label as string };
  }

  it('names the cell of its loop in what the model reads', () => {
    const { model, label } = bootstrap();
    model.bridge.snapshot = {
      variables: [
        frame('diary'),
        { name: 'i', label: 'i', kind: 'constant', value: '39' }
      ],
      packages: {}
    };
    const body = model._solveBody(
      { id: 'q', text: 'Is the trend linear?', type: 'model' },
      { kind: 'new', cell: 'boot', label: '' },
      null,
      null
    );
    expect(
      body.variables.map((variable: IVariable & { loop?: string }) => [
        variable.name,
        variable.loop
      ])
    ).toEqual([
      ['diary', undefined],
      ['i', label]
    ]);
  });

  it('names the cell of its loop in the item of a drop', () => {
    const { model, label } = bootstrap();
    model.variable = (name: string): IVariable => ({
      name,
      label: name,
      kind: 'constant',
      value: '39'
    });
    expect(model.itemJSON({ kind: 'variable', name: 'i', label: 'i' })).toEqual(
      { name: 'i', label: 'i', kind: 'constant', value: '39', loop: label }
    );
  });
});

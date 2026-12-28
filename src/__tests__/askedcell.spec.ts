/**
 * What a request to a model says of the notebook, and where in it a question
 * is asked (src/model/epimodel.ts). A question goes with the cells, and a
 * request for more questions or for their order with the titles of the code
 * cells. The server sends the model those around the asked place, so each
 * request gives the index of the asked cell.
 */
// The fake first: it quiets the warnings of JupyterLab's modules in jest.
import { fakeModel, until } from './fakes/model-fake';
import type { IFakeCell } from './fakes/model-fake';

import type { IItem, IOption, PlacementKind } from '../tokens';

/** Four code cells that never ran, so that they share the label "[ ]", and two texts. */
const CELLS: IFakeCell[] = [
  { id: 'intro', type: 'markdown', source: 'Pain over the first weeks.' },
  {
    id: 'load',
    source: 'import pandas as pd\nvisits = pd.read_csv("visits.csv")'
  },
  { id: 'weekly', source: 'weekly = visits.groupby("week").mean()' },
  { id: 'note', type: 'markdown', source: 'Pain falls.' },
  { id: 'fit', source: 'fit = smf.ols("pain ~ week", weekly).fit()' },
  { id: 'plot', source: 'weekly.plot()' }
];
const WEEKLY = 'weekly = visits.groupby("week").mean()';

const AGE: IItem = {
  kind: 'column',
  name: 'visits["age"]',
  label: 'age',
  parent: 'visits'
};
const PAIN: IItem = { ...AGE, name: 'visits["pain"]', label: 'pain' };
const NO_KEYS = { branch: false, parallel: false };

function option(id: string, extra: Partial<IOption> = {}): IOption {
  return {
    id,
    text: `Question ${id}`,
    type: 'descriptive',
    origin: 'template',
    probability: 0.5,
    reasons: [],
    placement: null,
    code: 'visits.describe()',
    ...extra
  };
}

/** A question that needs AI, whose answer has this place. */
function needsAI(kind: PlacementKind, cell: string | null): IOption {
  return option('ai', { placement: { kind, cell, label: '' }, code: null });
}

/**
 * A view of the cells whose model never answers, with the bodies of the
 * requests by their route. The server offers two questions for each request.
 */
function view(cells: IFakeCell[] = CELLS) {
  const { model } = fakeModel(cells);
  const sent: Record<string, any[]> = { answer: [], more: [], order: [] };
  const never = (route: string) => (body: unknown) => {
    sent[route].push(body);
    return new Promise<void>(() => undefined);
  };
  const offered = () => [option('a'), option('b')];
  Object.assign(model.settings, {
    offeredQuestions: 12,
    modelQuestions: 'always'
  });
  model.settings.models.ranking = 'remote';
  model.aiReady = () => true;
  model._listed = async () => undefined;
  model._cellNeeds = async () => false;
  model._stopUnsupported = () => false;
  model.itemJSON = (item: IItem) => item;
  model.api = {
    solve: never('answer'),
    agent: never('answer'),
    claudeQuestions: never('more'),
    rankQuestions: never('order'),
    drop: async () => ({
      title: '',
      note: null,
      mode: 'auto',
      options: offered(),
      placements: [{ kind: 'new', cell: 'load', label: '' }],
      preselected: []
    }),
    cellQuestions: async () => ({ questions: offered() })
  };
  /** The first body that this route gets once the analyst asks. */
  const first = async (route: string, ask: (model: any) => unknown) => {
    void ask(model);
    await until(() => sent[route].length > 0);
    return sent[route][0];
  };
  return { model, first };
}

describe('the cell that a question is asked at', () => {
  it.each<[string, (model: any) => unknown]>([
    ['a question about it', model => model.apply(needsAI('new', 'weekly'))],
    [
      'a follow-up of it',
      model => model.askOwn('Is it linear?', { cellId: 'weekly' })
    ],
    ['an edit of it', model => model.apply(needsAI('edit', 'weekly'))],
    ['a branch of it', model => model.apply(needsAI('branch', 'weekly'))],
    [
      'a quick look at it',
      model => {
        model.ask = { kind: 'cells', cells: ['weekly'], options: [] };
        return model.apply(needsAI('preview', null));
      }
    ]
  ])('goes to the model that answers %s', async (_question, ask) => {
    const body = await view().first('answer', ask);
    expect(body.cells[body.cell_index].code).toBe(WEEKLY);
  });

  it('goes to the model that answers a question about a text', async () => {
    const body = await view().first('answer', model =>
      model.apply(needsAI('new', 'note'))
    );
    expect(body.cells[body.cell_index]).toEqual({ text: 'Pain falls.' });
  });

  it('is the last cell for a question about the notebook', async () => {
    const body = await view().first('answer', model =>
      model.askOwn('What else could we ask?', 'notebook')
    );
    expect(body.cell_index).toBe(CELLS.length - 1);
  });

  it('goes to the model that adds questions to a column dropped onto it', async () => {
    const { context } = await view().first('more', model =>
      model.askDrop(AGE, { cellId: 'weekly' }, NO_KEYS, null)
    );
    expect(context.cells[context.cell_index]).toBe(`[ ] ${WEEKLY}`);
  });

  it.each<[string, (model: any) => unknown, number]>([
    [
      'a column dropped onto it',
      model => model.askDrop(AGE, { cellId: 'weekly' }, NO_KEYS, null),
      1
    ],
    [
      'several cells, as the lowest',
      model => model.askCells(['fit', 'load'], null),
      2
    ],
    ['the text below it', model => model.askNote('note', null), 1],
    ['a text above all code cells', model => model.askNote('intro', null), -1]
  ])(
    'goes to the model that orders the questions of %s',
    async (_request, ask, index) => {
      const { context } = await view().first('order', ask);
      expect(context.cell_index).toBe(index);
    }
  );

  it('is the one that the answer goes after for a column dropped onto another', async () => {
    // The answer goes below the last cell that ran, and not after the load.
    const ran = CELLS.map(cell =>
      cell.id === 'load' || cell.id === 'weekly' ? { ...cell, count: 1 } : cell
    );
    const { model, first } = view(ran);
    model.bridge.hasRun = () => true;
    const { context } = await first('order', () =>
      model.askDrop(AGE, { item: PAIN }, NO_KEYS, null)
    );
    expect(context.cell_index).toBe(1);
  });

  /** A view whose kernel knows the names that each cell makes and reads. */
  function analysed() {
    const names: Record<string, { defs: string[]; uses: string[] }> = {
      load: { defs: ['pd', 'visits'], uses: [] },
      weekly: { defs: ['weekly'], uses: ['visits'] },
      fit: { defs: ['fit'], uses: ['weekly'] },
      // It reads pd too, which the first cell only imports.
      plot: { defs: [], uses: ['pd', 'weekly'] }
    };
    const made = view();
    made.model.bridge.analysis = (id: string) => ({
      ...names[id],
      columns: {},
      decisions: [],
      attachments: []
    });
    return made;
  }

  it('comes with the cells that make its variables', async () => {
    const body = await analysed().first('answer', model =>
      model.apply(needsAI('new', 'plot'))
    );
    expect(body.makers).toEqual([2]);
  });

  it.each([
    ['the other cell of a question about two', ['fit', 'plot'], [2, 4]],
    ['the cells that make the variables of both', ['weekly', 'plot'], [1, 2]]
  ])('comes with %s', async (_which, cells, makers) => {
    const body = await analysed().first('answer', model => {
      model.ask = { kind: 'cells', cells, options: [] };
      return model.apply(needsAI('new', 'plot'));
    });
    expect(body.makers).toEqual(makers);
  });
});

describe('the cells that go with a question', () => {
  it('are all the texts and all the code of the notebook, in order', async () => {
    const { cells } = await view().first('answer', model =>
      model.askOwn('Is there anything wrong here?', { cellId: 'weekly' })
    );
    expect(cells.map((cell: any) => cell.text ?? cell.code)).toEqual(
      CELLS.map(cell => cell.source)
    );
  });
});

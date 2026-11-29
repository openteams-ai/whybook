/**
 * Names that a notebook keeps in its `whybook` metadata (src/model/restore.ts,
 * listing and namedDecisions). The server writes the name of a kept
 * variable and the parameter of a kept decision into the code of a
 * question, and one click on the question runs it. A notebook from someone
 * else can keep code in their place: the view lists no such variable and
 * shows no such chip. No kernel starts.
 */
import './fakes/quiet';

import type * as nbformat from '@jupyterlab/nbformat';

import { storedAnalysis } from '../model/restore';
import type { IDecision } from '../tokens';
import { benchModel, notebookOf } from './fakes/bench-fake';

const CELL_1 =
  'import pandas as pd\n\nvisits = pd.DataFrame({"patient_id": [1, 1, 2, 2, 3, 3], "week": [1, 2, 1, 2, 1, 2], "pain": [3.0, 4.0, 8.0, 7.0, 5.0, 2.0]})\nrecent = visits.head()';
const CELL_2 =
  'sites = pd.DataFrame({"patient_id": [1, 2, 3], "site": ["north", "south", "north"]})';

// The server writes it as the parameter's name: visits.head(<PARAM>=5).
const PARAM = "n=5 if open('MARKER_param', 'w') else 5); dict(n";
// The server writes it where it means the name of a frame.
const FRAME = "[open('MARKER_frame', 'w'), visits][1]";

const HEAD_N: IDecision = {
  name: 'n',
  value: '5',
  provenance: 'defaulted',
  param: 'n',
  function: 'head'
};

const READ_NA: IDecision = {
  name: 'na.strings',
  value: '"NA"',
  provenance: 'defaulted',
  param: 'na.strings',
  function: 'utils::read.csv'
};

/** A frame as the notebook keeps it, made by `cell`. */
function frame(name: string, cell: string, columns: string[]) {
  return {
    name,
    label: name,
    kind: 'dataframe',
    type: 'pandas.DataFrame',
    rows: 3,
    n_columns: columns.length,
    cell,
    columns: columns.map(label => ({
      label,
      dtype: 'Int64',
      missing: 0,
      tag: 'num',
      kind: 'numeric',
      unique: 3
    }))
  };
}

const VISITS = frame('visits', 'cell-1', ['patient_id', 'week', 'pain']);

/**
 * The notebook of the security pass's proof (make_notebook.py): two cells
 * that build two tables, the decisions that cell 1 keeps, with its kept
 * analysis or without it, and the variables that the notebook keeps.
 */
function notebook(
  decisions: IDecision[],
  analysis: boolean,
  variables: unknown[]
): nbformat.INotebookContent {
  const kept = storedAnalysis(
    {
      defs: ['pd', 'recent', 'visits'],
      uses: [],
      formulas: [],
      columns: {},
      decisions,
      attachments: []
    },
    CELL_1
  );
  const content = notebookOf([
    { id: 'intro', type: 'markdown', source: '# Pain by visit' },
    {
      id: 'cell-1',
      source: CELL_1,
      meta: { decisions, ...(analysis ? { analysis: kept } : {}) }
    },
    { id: 'cell-2', source: CELL_2 }
  ]);
  content.metadata = {
    kernelspec: {
      display_name: 'Python 3 (ipykernel)',
      language: 'python',
      name: 'python3'
    },
    whybook: { format: 0, variables: variables as any }
  };
  return content;
}

describe('a notebook that keeps code in place of a name', () => {
  it.each([
    ['with the analysis of its cell', true],
    ['without the analysis of its cell', false]
  ])(
    'shows no chip for a decision whose parameter is code, kept %s',
    (_, analysis) => {
      const { model } = benchModel(
        notebook([{ ...HEAD_N, param: PARAM }], analysis, [VISITS])
      );
      expect(model.cell('cell-1')?.decisions).toEqual([]);
      model.dispose();
    }
  );

  it('shows no chip for a decision whose function is code', () => {
    const { model } = benchModel(
      notebook(
        [{ ...HEAD_N, function: "head(); open('MARKER_function', 'w')" }],
        true,
        [VISITS]
      )
    );
    expect(model.cell('cell-1')?.decisions).toEqual([]);
    model.dispose();
  });

  it('lists no kept variable whose name is code', () => {
    const { model } = benchModel(
      notebook([], false, [
        VISITS,
        frame(FRAME, 'cell-2', ['patient_id', 'site'])
      ])
    );
    expect(model.variables().map(variable => variable.name)).toEqual([
      'visits'
    ]);
    model.dispose();
  });
});

describe('a notebook that keeps ordinary names', () => {
  it('shows the chips of its decisions, of Python and of R', () => {
    const { model } = benchModel(notebook([HEAD_N, READ_NA], true, [VISITS]));
    expect(
      model.cell('cell-1')?.decisions.map(decision => decision.param)
    ).toEqual(['n', 'na.strings']);
    model.dispose();
  });

  it.each(['<lambda>', '?'])(
    'shows the chip of a decision in a call that the kernel named %s',
    called => {
      const { model } = benchModel(
        notebook([{ ...HEAD_N, function: called }], true, [VISITS])
      );
      expect(
        model.cell('cell-1')?.decisions.map(decision => decision.function)
      ).toEqual([called]);
      model.dispose();
    }
  );

  it('lists its kept variables as from the last run, of Python and of R', () => {
    const { model } = benchModel(
      notebook([], false, [VISITS, frame('sites.R', 'cell-2', ['site'])])
    );
    expect(
      model.variables().map(variable => [variable.name, variable.stale])
    ).toEqual([
      ['visits', true],
      ['sites.R', true]
    ]);
    model.dispose();
  });
});

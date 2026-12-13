/**
 * The columns of a frame whose values repeat over its rows, which the
 * server's rule of repeated units reads (design iteration 1.172): each of 8
 * donors holds 16 to 37 of 206 mice, and has one diagnosis. The kernel lists
 * counts and column labels only, and the view sends them as they are.
 */
import './fakes/quiet';

import { prepareVariable } from '../model/kernel';
import type { IColumn, IRepeat, IVariable } from '../tokens';
import { benchModel } from './fakes/bench-fake';

const column = (label: string, extra: Partial<IColumn>): IColumn => ({
  name: '',
  label,
  parent: '',
  kind: 'categorical',
  tag: 'cat',
  ...extra
});

const DONOR: IRepeat = {
  column: 'Donor',
  units: 8,
  rows: [16, 24.5, 37],
  missing: 0,
  fixed: ['ASD_diagnosis'],
  over: []
};

const MICE: IVariable = {
  name: 'mice',
  label: 'mice',
  kind: 'dataframe',
  type: 'pandas.DataFrame',
  rows: 206,
  n_columns: 2,
  columns: [
    column('Donor', { unique: 8 }),
    column('ASD_diagnosis', { kind: 'binary', unique: 2 })
  ],
  repeats: [DONOR]
};

function contextFrames(variable: IVariable): Record<string, any> {
  const { model } = benchModel([
    { id: 'load', source: 'mice = pd.read_csv("mice.csv")', count: 1 }
  ]);
  (model.sessionContext as any).session = { kernel: {} };
  (model.bridge as any)._snapshot = {
    variables: [prepareVariable(variable)],
    packages: {}
  };
  const frames = model.serverContext().frames as Record<string, any>;
  model.dispose();
  return frames;
}

describe('the context of a request to the server', () => {
  it('sends the columns whose values repeat over the rows of a frame', () => {
    expect(contextFrames(MICE).mice.repeats).toEqual([DONOR]);
  });

  it('sends no repeats for a frame whose listing gives none', () => {
    const { repeats: _r, ...plain } = MICE;
    expect(contextFrames(plain).mice).not.toHaveProperty('repeats');
  });
});

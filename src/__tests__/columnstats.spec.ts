/**
 * The count of values and the range of each column of a frame, which the
 * server's rules of a batch and of the order of the samples read (design
 * iterations 1.163 and 1.164): a lane of 5 levels beside a species of 2,
 * and MouseID from 1 to 75. A frame of more than 400 columns, such as 4,812
 * proteins, sends none.
 */
import './fakes/quiet';

import { prepareVariable } from '../model/kernel';
import { columnStats, MAX_STATS_COLUMNS } from '../model/columnstats';
import type { IColumn, IVariable } from '../tokens';
import { benchModel } from './fakes/bench-fake';

const column = (label: string, extra: Partial<IColumn>): IColumn => ({
  name: '',
  label,
  parent: '',
  kind: 'categorical',
  tag: 'cat',
  ...extra
});

const SAMPLES: IVariable = {
  name: 'samples',
  label: 'samples',
  kind: 'dataframe',
  type: 'pandas.DataFrame',
  rows: 26,
  n_columns: 3,
  columns: [
    column('lane', { unique: 5, levels: undefined }),
    column('species', {
      kind: 'binary',
      unique: 2,
      levels: ['human', 'mouse']
    }),
    column('MouseID', {
      kind: 'numeric',
      tag: 'num',
      unique: 75,
      min: 1,
      max: 75
    })
  ]
};

describe('columnStats', () => {
  it('gives the count of values and the lowest and highest value of each column, by label', () => {
    expect(columnStats(SAMPLES.columns!)).toEqual({
      lane: { unique: 5 },
      species: { unique: 2 },
      MouseID: { unique: 75, min: 1, max: 75 }
    });
  });

  it('gives none for a frame of more than 400 columns', () => {
    const proteins = Array.from({ length: MAX_STATS_COLUMNS + 1 }, (_, index) =>
      column(`protein${index}`, { kind: 'numeric', tag: 'num', unique: 300 })
    );
    expect(columnStats(proteins)).toBeNull();
  });

  it('gives none for a frame whose listing counts no column', () => {
    expect(columnStats([column('lane', {})])).toBeNull();
  });
});

describe('the context of a request to the server', () => {
  it('sends the counts and ranges of the columns of a frame beside their tags', () => {
    const { model } = benchModel([
      { id: 'load', source: 'samples = pd.read_csv("samples.csv")', count: 1 }
    ]);
    (model.sessionContext as any).session = { kernel: {} };
    (model.bridge as any)._snapshot = {
      variables: [prepareVariable(SAMPLES)],
      packages: {}
    };
    expect((model.serverContext().frames as any).samples).toEqual({
      rows: 26,
      columns: { lane: 'cat', species: 'cat', MouseID: 'num' },
      stats: {
        lane: { unique: 5 },
        species: { unique: 2 },
        MouseID: { unique: 75, min: 1, max: 75 }
      }
    });
    model.dispose();
  });
});

/**
 * The dates inside sample IDs, which the server's rule of a date code reads
 * (design iteration 1.170): in PanSeer, six digits of TSH-PL180513004 read
 * as a date, in the index of `info` and in the lists of each group.
 */
import './fakes/quiet';

import { prepareVariable } from '../model/kernel';
import { idCodes } from '../model/idcodes';
import type { IIdCode, IVariable } from '../tokens';
import { benchModel } from './fakes/bench-fake';

const code = (codes: number, ids: number, extra: Partial<IIdCode> = {}) =>
  ({
    format: 'YYMMDD',
    digits: 6,
    run: 0,
    codes,
    ids,
    of: ids,
    ...extra
  }) as IIdCode;

const GROUPS = {
  groups: ['healthy_samples', 'pre_diagnosis_samples'],
  group_codes: 13,
  group_ids: 605
};

const INFO: IVariable = {
  name: 'info',
  label: 'info',
  kind: 'dataframe',
  type: 'pandas.DataFrame',
  rows: 828,
  n_columns: 2,
  id_code: code(17, 828),
  columns: [
    {
      name: '',
      label: 'Sample Type',
      parent: '',
      kind: 'categorical',
      tag: 'cat',
      unique: 3
    },
    {
      name: '',
      label: 'sample',
      parent: '',
      kind: 'text',
      tag: 'text',
      unique: 828,
      id_code: code(17, 828)
    }
  ]
};

const HEALTHY: IVariable = {
  name: 'healthy_samples',
  label: 'healthy_samples',
  kind: 'other',
  type: 'builtins.list',
  length: 414,
  id_code: code(10, 414, GROUPS)
};

const CUTOFF: IVariable = {
  name: 'CUTOFF',
  label: 'CUTOFF',
  kind: 'constant',
  value: '0.581'
};

describe('idCodes', () => {
  it("gives the date of a frame's index, of its columns and of a list, by variable", () => {
    expect(idCodes([INFO, HEALTHY, CUTOFF])).toEqual({
      info: { index: code(17, 828), columns: { sample: code(17, 828) } },
      healthy_samples: { items: code(10, 414, GROUPS) }
    });
  });

  it('gives none when no variable holds IDs with a date', () => {
    expect(idCodes([CUTOFF])).toBeNull();
  });
});

describe('the context of a request to the server', () => {
  it('sends the dates inside the IDs with the frames', () => {
    const { model } = benchModel([
      { id: 'load', source: 'info = pd.read_csv("info.csv")', count: 1 }
    ]);
    (model.sessionContext as any).session = { kernel: {} };
    (model.bridge as any)._snapshot = {
      variables: [prepareVariable(INFO), HEALTHY],
      packages: {}
    };
    expect(model.serverContext().ids).toEqual({
      info: { index: code(17, 828), columns: { sample: code(17, 828) } },
      healthy_samples: { items: code(10, 414, GROUPS) }
    });
    model.dispose();
  });
});

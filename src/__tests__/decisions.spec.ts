import {
  allCalls,
  attributed,
  callChoice,
  callName,
  chipText,
  chosenValue,
  decisionChips,
  decisionKey,
  inCardOrder,
  libraryOf,
  rowsLines,
  sameValue,
  sourceNote,
  withoutDrawing
} from '../model/decisions';
import type { IDecision, IOption } from '../tokens';

const literal = (
  name: string,
  value: string,
  param: string | null = null
): IDecision => ({
  name,
  value,
  provenance: 'literal',
  param,
  function: param ? 'drop_sparse' : null
});

describe('attributed', () => {
  it('gives the analyst the values of the code they wrote', () => {
    const decisions = attributed([literal('n_boot', '1000', 'n_boot')], {});
    expect(decisions[0].provenance).toBe('you');
  });

  it('gives the AI the values of code the view wrote, and the analyst the value they typed', () => {
    // "What if MIN_DAYS were 21?": a template copied the cell and added the
    // value typed in the box; the copied literals keep the AI's mark.
    const decisions = attributed(
      [
        literal('min_days', '21', 'min_days'),
        literal('n_boot', '1000', 'n_boot'),
        {
          name: 'how',
          value: "'inner'",
          provenance: 'library_default',
          param: 'how'
        }
      ],
      {
        written_by: 'agent',
        user_values: [{ name: 'MIN_DAYS', param: 'min_days', value: '21' }]
      }
    );
    expect(decisions.map(decision => decision.provenance)).toEqual([
      'you',
      'agent',
      'library_default'
    ]);
  });

  it('finds a value in a branch that renamed what its cell defines, and not another value', () => {
    const meta = {
      written_by: 'agent' as const,
      user_values: [{ name: 'ALPHA', param: null, value: '0.3' }]
    };
    expect(
      attributed([literal('ALPHA_if_0_3', '0.3')], meta)[0].provenance
    ).toBe('you');
    // The same name with another value, as after an edit by a model.
    expect(attributed([literal('ALPHA', '0.5')], meta)[0].provenance).toBe(
      'agent'
    );
  });

  it('gives the analyst the path of a file they dropped or clicked, and the AI the other values', () => {
    // "Load visits.csv as visits", from a file dropped on the view: the view
    // wrote the cell, and the analyst chose the file.
    const read = (value: string, param = 'filepath_or_buffer'): IDecision => ({
      name: param,
      value,
      provenance: 'literal',
      param,
      function: 'read_csv',
      calls: [{ line: 1, col: 9, target: 'visits' }]
    });
    const meta = {
      written_by: 'agent' as const,
      user_values: [
        { name: 'visits.csv', value: 'data/visits.csv', file: true }
      ]
    };
    const decisions = attributed(
      [
        read("'data/visits.csv'"),
        read("'\\t'", 'sep'),
        // A model that wrote the load from the notebook's data folder.
        read('"visits.csv"'),
        read("'old/visits.csv'")
      ],
      meta
    );
    expect(decisions.map(decision => decision.provenance)).toEqual([
      'you',
      'agent',
      'you',
      'agent'
    ]);
  });
});

describe('sameValue', () => {
  it('reads one value in the ways Python writes it', () => {
    expect(sameValue('21', '21.0')).toBe(true);
    expect(sameValue('1e3', '1000.0')).toBe(true);
    expect(sameValue(`'left'`, '"left"')).toBe(true);
    expect(sameValue('[7, 14]', '[7,14]')).toBe(true);
    expect(sameValue('21', '22')).toBe(false);
    expect(sameValue(`'left'`, `'right'`)).toBe(false);
  });
});

describe('chosenValue', () => {
  const decision: IDecision = {
    name: 'MIN_DAYS',
    value: '14',
    provenance: 'defaulted',
    param: 'min_days',
    function: 'drop_sparse'
  };
  const option = (text: string): IOption => ({
    id: text,
    text,
    type: 'model',
    origin: 'template',
    probability: 0.6,
    reasons: [],
    placement: null,
    code: 'x = 1'
  });

  it('takes a value typed in the box, or picked from the list', () => {
    expect(
      chosenValue(decision, option('What if MIN_DAYS were 21?'), '21')
    ).toEqual({ name: 'MIN_DAYS', param: 'min_days', value: '21' });
    expect(chosenValue(decision, option('What if MIN_DAYS were 7?'))).toEqual({
      name: 'MIN_DAYS',
      param: 'min_days',
      value: '7'
    });
    // Choosing the default in the cell keeps its value, now the analyst's.
    expect(
      chosenValue(decision, option('Choose MIN_DAYS in [14]'))?.value
    ).toBe('14');
  });

  it('leaves a sweep of values to the template', () => {
    expect(
      chosenValue(decision, option('Compare MIN_DAYS = 7, 14, 21 in one table'))
    ).toBeNull();
  });
});

describe('chosenValue for one call of several', () => {
  const how: IDecision = {
    name: 'how',
    value: "'inner'",
    provenance: 'library_default',
    param: 'how',
    function: 'DataFrame.merge'
  };
  const option = (text: string): IOption => ({
    id: text,
    text,
    type: 'model',
    origin: 'template',
    probability: 0.6,
    reasons: [],
    placement: null,
    code: 'x = 1'
  });

  it('reads the value before the place it goes into', () => {
    for (const where of [
      ' in the merge with weather',
      ' in both merges',
      ' in all 3 merges',
      ' in the ribbon of february on line 7'
    ]) {
      expect(
        chosenValue(how, option(`What if how were "left"${where}?`))?.value
      ).toBe('"left"');
    }
    expect(
      chosenValue(how, option('Choose how in [4], in the merge with weather'))
        ?.value
    ).toBe("'inner'");
  });
});

/** Home energy [4]: two merges that leave how='inner', and two constants of energy.py. */
const DAILY: IDecision[] = [
  {
    name: 'BASE_TEMP_C',
    value: '15.5',
    provenance: 'defaulted',
    param: 'base',
    function: 'add_degree_days',
    source: { file: 'energy.py', line: 12 },
    calls: [{ line: 7, col: 10, target: 'readings' }]
  },
  {
    name: 'how',
    value: "'inner'",
    provenance: 'library_default',
    param: 'how',
    function: 'DataFrame.merge',
    note: 'rows without a match in both frames are dropped',
    calls: [
      { line: 5, col: 5, target: 'homes' },
      { line: 6, col: 5, target: 'weather' }
    ]
  }
];

describe('decisionChips', () => {
  it('shows the name and the value, short, and one chip for calls that agree', () => {
    const [base, merges] = decisionChips(DAILY);
    expect([base.text, base.count, base.target]).toEqual([
      'BASE_TEMP_C 15.5',
      1,
      null
    ]);
    expect([merges.text, merges.count, merges.target]).toEqual([
      'inner join',
      2,
      null
    ]);
    // The tooltip is short: the value as code, and the calls "×2" covers.
    // The library, the reason and who flagged the default are in the popover.
    expect(merges.tooltip.split('\n')).toEqual([
      "how = 'inner'",
      'In both merges: the merge with homes (line 5) and the merge with weather (line 6).'
    ]);
    expect(base.tooltip.split('\n')).toEqual([
      'BASE_TEMP_C = 15.5',
      'parameter base of add_degree_days, line 7'
    ]);
  });

  it('names the frame of each call where the calls of a function leave different values', () => {
    // The branch that tried how="left" in the merge with weather alone.
    const chips = decisionChips([
      { ...DAILY[1], calls: [{ line: 5, col: 5, target: 'homes' }] },
      {
        name: 'how',
        value: '"left"',
        provenance: 'you',
        param: 'how',
        function: 'merge',
        calls: [{ line: 6, col: 5, target: 'weather' }]
      }
    ]);
    expect(chips.map(chip => [chip.text, chip.target])).toEqual([
      ['inner join', 'homes'],
      ['left join', 'weather']
    ]);
    expect(chips[1].tooltip.split('\n')).toEqual([
      'how = "left"',
      'In the merge with weather (line 6).'
    ]);
  });

  it('shows the file that a read reads by its name, and does not repeat the frame', () => {
    const read = (value: string, target: string, line: number): IDecision => ({
      name: 'filepath_or_buffer',
      value,
      provenance: 'you',
      param: 'filepath_or_buffer',
      function: 'read_csv',
      calls: [{ line, col: 11, target }]
    });
    const chips = decisionChips([
      read("'homes.csv'", 'homes', 1),
      read("'data/weather.csv'", 'weather', 2),
      {
        name: 'path',
        value: "'readings.parquet'",
        provenance: 'you',
        param: 'path',
        function: 'read_parquet',
        calls: [{ line: 4, col: 14, target: 'readings' }]
      }
    ]);
    expect(chips.map(chip => [chip.text, chip.target])).toEqual([
      ['homes.csv', null],
      ['weather.csv', null],
      ['readings.parquet', null]
    ]);
    // Another literal of a read is not a file.
    expect(
      chipText({
        name: 'encoding',
        value: "'latin-1'",
        provenance: 'you',
        param: 'encoding',
        function: 'read_csv'
      })
    ).toBe('encoding latin-1');
    // A constant that a file defines keeps its name: the variable matters more than its path.
    expect(
      chipText({
        name: 'READINGS_PATH',
        value: "'data/readings.parquet'",
        provenance: 'defaulted',
        param: 'path',
        function: 'read_readings'
      })
    ).toBe('READINGS_PATH data/readings.parquet');
  });

  it('names the function of each of two chips that show the same words for calls of different functions', () => {
    // x.mean(skipna=False) and missing.sum(skipna=False): the kernel's
    // analysis makes a decision of each function.
    const skipna = (func: string, line: number): IDecision => ({
      name: 'skipna',
      value: 'False',
      provenance: 'you',
      param: 'skipna',
      function: func,
      calls: [{ line, col: 4, target: null }]
    });
    const chips = decisionChips([skipna('mean', 3), skipna('sum', 5)]);
    expect(chips.map(chip => [chip.text, chip.target])).toEqual([
      ['skipna False', 'mean'],
      ['skipna False', 'sum']
    ]);
    expect(chips[1].tooltip.split('\n')).toEqual([
      'skipna = False',
      'In the sum (line 5).'
    ]);
    // Chips of other words name no function.
    expect(
      decisionChips([
        skipna('mean', 3),
        { ...skipna('sum', 5), value: 'True' }
      ]).map(chip => chip.target)
    ).toEqual([null, null]);
    // A decision kept before the calls were listed names its function too.
    const kept = { ...skipna('sum', 5), calls: undefined };
    expect(
      decisionChips([skipna('mean', 3), kept]).map(chip => [
        chip.target,
        chip.tooltip.split('\n')[1]
      ])
    ).toEqual([
      ['mean', 'In the mean (line 3).'],
      ['sum', 'parameter skipna of sum']
    ]);
  });

  it('draws a decision kept before the calls were listed as one chip', () => {
    const kept: IDecision[] = [
      {
        name: 'how',
        value: "'inner'",
        provenance: 'library_default',
        param: 'how',
        function: 'DataFrame.merge'
      },
      {
        name: 'min_days_values',
        value: '[7, 14, 21]',
        provenance: 'agent',
        param: null,
        function: null
      }
    ];
    const chips = decisionChips(kept);
    expect(chips.map(chip => [chip.text, chip.count, chip.target])).toEqual([
      ['inner join', 1, null],
      ['min_days_values [7, 14, 21]', 1, null]
    ]);
    // A value that an agent wrote says so: its AI tag has no tooltip of its own.
    expect(chips[1].tooltip.split('\n')).toEqual([
      'min_days_values = [7, 14, 21]',
      'Chosen by AI.'
    ]);
    expect(new Set(kept.map(decisionKey)).size).toBe(2);
  });

  it('writes the folder that the URLs of calls of one function share once, on the first chip, as the six downloads of ThinkStats2’s chapter 3', () => {
    // [1] of chap03ex.ipynb calls download(url) six times, each with a file
    // of one folder, and its six chips wrote the folder six times (design
    // iteration 1.141).
    const folder =
      'https://github.com/AllenDowney/ThinkStats2/raw/master/code/';
    const download = (file: string, line: number): IDecision => ({
      name: 'url',
      value: `'${folder}${file}'`,
      provenance: 'you',
      param: 'url',
      function: 'download',
      calls: [{ line, col: 0, target: null }]
    });
    const chips = decisionChips([
      download('thinkstats2.py', 13),
      download('thinkplot.py', 14),
      download('nsfg.py', 15),
      download('first.py', 16),
      download('2002FemPreg.dct', 19),
      download('2002FemPreg.dat.gz', 20)
    ]);
    // The first chip writes the folder: the owner and the repository of
    // ThinkStats2, and the file. The others write what follows the folder.
    const [first, ...rest] = chips;
    expect(first.text).toContain('AllenDowney/ThinkStats2');
    expect(first.text).toMatch(/thinkstats2\.py/);
    expect(first.text).not.toContain('…');
    expect(rest.map(chip => [chip.text, chip.target])).toEqual([
      ['url …/thinkplot.py', 'line 14'],
      ['url …/nsfg.py', 'line 15'],
      ['url …/first.py', 'line 16'],
      ['url …/2002FemPreg.dct', 'line 19'],
      ['url …/2002FemPreg.dat.gz', 'line 20']
    ]);
    expect(first.target).toBe('line 13');
    // The tooltip of each chip gives its URL in full.
    expect(chips[1].tooltip.split('\n')[0]).toBe(
      `url = '${folder}thinkplot.py'`
    );
    // Two files of a cell's later download: the folder once on that card too.
    const later = decisionChips([
      download('2002FemResp.dct', 1),
      download('2002FemResp.dat.gz', 2)
    ]).map(chip => chip.text);
    expect(later[0]).toContain('AllenDowney/ThinkStats2');
    expect(later[1]).toBe('url …/2002FemResp.dat.gz');
    // A URL alone, URLs of two hosts, and paths that are no URL are not cut.
    expect(decisionChips([download('relay.py', 1)])[0].text).not.toContain('…');
    const other = (value: string, line: number): IDecision => ({
      ...download('', line),
      value: `'${value}'`
    });
    const hosts = decisionChips([
      other('https://example.org/a.csv', 1),
      other('https://example.com/b.csv', 2)
    ]).map(chip => chip.text);
    expect(hosts[0]).toMatch(/example\.org\/a\.csv$/);
    expect(hosts[1]).toMatch(/example\.com\/b\.csv$/);
    expect(
      decisionChips([
        other('data/2002/a.csv', 1),
        other('data/2002/b.csv', 2)
      ]).map(chip => chip.text)
    ).toEqual(['url data/2002/a.csv', 'url data/2002/b.csv']);
  });
});

describe('the values that label a drawing', () => {
  const option = (
    name: string,
    value: string,
    fn: string,
    provenance: IDecision['provenance'] = 'literal'
  ): IDecision => ({
    name,
    value,
    provenance,
    param: name,
    function: fn,
    calls: [{ line: 1, col: 0 }]
  });

  it('show no chip in any function, written or left at a default of the analyst’s function, as thinkplot.Config(xlabel=...) of ThinkStats2', () => {
    const kept: IDecision[] = [
      option('xlabel', "'Class size'", 'Config'),
      option('ylabel', "'PMF'", 'Config'),
      option('title', "'Class sizes'", 'Config'),
      option('label', "'observed'", 'BiasPmf'),
      option('label', 'None', 'Copy', 'defaulted'),
      option('zlabel', "'z'", '__init__', 'defaulted'),
      // A default that a constant of the analyst's module holds.
      {
        ...option('PLOT_TITLE', "'PMF'", 'pre_plot', 'defaulted'),
        param: 'suptitle'
      },
      // The other values of the same calls stay.
      option('num', '2', 'PrePlot'),
      option('rows', 'None', 'PrePlot', 'defaulted'),
      option('legend', 'False', 'Config'),
      // A name that the cell assigns is no option of a call.
      {
        name: 'title',
        value: "'Results'",
        provenance: 'literal',
        param: null,
        function: null
      }
    ];
    expect(withoutDrawing(kept).map(decision => decision.name)).toEqual([
      'num',
      'rows',
      'legend',
      'title'
    ]);
  });
});

describe('the calls of a chip', () => {
  const merges = DAILY[1];

  it('are named by the frame each joins or reads, with the line where two share one', () => {
    expect(allCalls(merges)).toBe('both merges');
    expect(merges.calls!.map(call => callChoice(merges, call))).toEqual([
      'Merge with homes',
      'Merge with weather'
    ]);
    const three: IDecision = {
      ...merges,
      calls: [...merges.calls!, { line: 9, col: 4, target: 'homes' }]
    };
    expect(allCalls(three)).toBe('all 3 merges');
    expect(callName(three, three.calls![0])).toBe(
      'the merge with homes on line 5'
    );
    // The tooltip gives every line once.
    expect(decisionChips([three])[0].tooltip).toContain(
      'In all 3 merges: the merge with homes (line 5), the merge with weather (line 6) and the merge with homes (line 9).'
    );
    const ribbons: IDecision = {
      name: 'ci',
      value: "'normal'",
      provenance: 'library_default',
      param: 'ci',
      function: 'plots.ribbon',
      calls: [
        { line: 6, col: 8, target: 'february' },
        { line: 7, col: 8, target: null }
      ]
    };
    expect(allCalls(ribbons)).toBe('both calls');
    expect(ribbons.calls!.map(call => callChoice(ribbons, call))).toEqual([
      'ribbon of february',
      'ribbon on line 7'
    ]);
    expect(decisionChips([ribbons])[0].tooltip).toContain(
      'In both calls: the ribbon of february (line 6) and the ribbon (line 7).'
    );
  });
});

describe('what a join did to the rows', () => {
  /** The merge of [6] of the capsule-gut case: the keys repeat in diet, and 218 rows become 390. */
  const diet: IDecision = {
    name: 'how',
    value: "'left'",
    provenance: 'you',
    param: 'how',
    function: 'merge',
    calls: [
      {
        line: 11,
        col: 52,
        target: 'diet',
        rows: {
          left: 218,
          right: 343,
          out: 390,
          times: 1,
          frame: 'df_bs',
          unmatched: 0,
          repeated: 155,
          fewest: 2,
          most: 3
        }
      }
    ]
  };
  /** Home energy [4] in a copy whose weather lacks two weeks of one region (design iteration 1.53). */
  const daily: IDecision = {
    ...DAILY[1],
    calls: [
      {
        ...DAILY[1].calls![0],
        rows: {
          left: 122779,
          right: 100,
          out: 122779,
          times: 1,
          frame: 'readings'
        }
      },
      {
        ...DAILY[1].calls![1],
        rows: {
          left: 122779,
          right: 2152,
          out: 121392,
          times: 1,
          frame: 'readings',
          unmatched: 1387,
          repeated: 0
        }
      }
    ]
  };

  it('adds the rows that a merge repeats to its chip, and says why in its tooltip', () => {
    const [chip] = decisionChips([diet]);
    expect([chip.text, chip.target, chip.rows]).toEqual([
      'left join',
      null,
      '+172 rows'
    ]);
    expect(chip.tooltip.split('\n')).toEqual([
      "how = 'left'",
      'parameter how of merge, line 11',
      '218 rows of df_bs become 390. 155 of them match 2 or 3 rows of diet, so the merge repeats them.'
    ]);
    expect(rowsLines(diet)).toEqual([chip.tooltip.split('\n')[2]]);
  });

  it('subtracts the rows that an inner join drops, and names the join that drops them, as design iteration 1.53 approved', () => {
    const [chip] = decisionChips([daily]);
    expect([chip.text, chip.count, chip.rows]).toEqual([
      'inner join',
      2,
      '−1,387 rows'
    ]);
    // The merge with homes kept every row, and has no line of its own.
    expect(rowsLines(daily)).toEqual([
      "In the merge with weather (line 6), 122,779 rows of readings become 121,392. 1,387 of them (1.1%) match no row of weather, so the merge drops them. how='left' keeps them, with the columns of weather missing."
    ]);
  });

  it('leaves out what how="left" keeps where the analyst chose the inner join', () => {
    const chosen: IDecision = { ...daily, provenance: 'you' };
    expect(rowsLines(chosen)[0]).toMatch(/so the merge drops them\.$/);
  });

  it('shows no count for a merge that kept every row', () => {
    const kept: IDecision = { ...daily, calls: [daily.calls![0]] };
    const [chip] = decisionChips([kept]);
    expect(chip.rows).toBeNull();
    expect(chip.tooltip.split('\n')).toEqual([
      "how = 'inner'",
      'parameter how of DataFrame.merge, line 5'
    ]);
  });

  it('counts the rows that an outer join adds from the frame it joins', () => {
    const outer: IDecision = {
      name: 'how',
      value: "'outer'",
      provenance: 'you',
      param: 'how',
      function: 'merge',
      calls: [
        {
          line: 1,
          col: 9,
          target: 'ids',
          rows: {
            left: 3,
            right: 3,
            out: 4,
            times: 1,
            frame: 'bs',
            unmatched: 1,
            repeated: 0,
            added: 1
          }
        }
      ]
    };
    expect(decisionChips([outer])[0].rows).toBe('+1 row');
    expect(rowsLines(outer)).toEqual([
      '3 rows of bs become 4. 1 row of ids matches no row of bs, so the merge adds it.'
    ]);
  });

  it('gives the rows of a merge in a loop in all', () => {
    const loop: IDecision = {
      ...diet,
      calls: [
        {
          ...diet.calls![0],
          rows: { left: 9, right: 9, out: 6, times: 3, frame: 'bs' }
        }
      ]
    };
    expect(decisionChips([loop])[0].rows).toBe('−3 rows');
    expect(rowsLines(loop)).toEqual([
      'The merge ran 3 times: 9 rows of bs became 6 in all.'
    ]);
  });

  it('writes both counts where one merge dropped rows and another added some', () => {
    const both: IDecision = {
      ...daily,
      calls: [
        {
          ...daily.calls![0],
          rows: { left: 10, right: 12, out: 15, times: 1, repeated: 5 }
        },
        daily.calls![1]
      ]
    };
    expect(decisionChips([both])[0].rows).toBe('−1,387 +5 rows');
  });

  it('reads no rows that a notebook keeps in another form, or on a chip that is no join', () => {
    const odd = {
      ...diet,
      calls: [
        { ...diet.calls![0], rows: { left: '218', right: 343, out: 390 } }
      ]
    } as unknown as IDecision;
    expect(decisionChips([odd])[0].rows).toBeNull();
    expect(rowsLines(odd)).toEqual([]);
    const suffixes: IDecision = {
      ...diet,
      name: 'suffixes',
      value: "('', '_diet')",
      param: 'suffixes'
    };
    expect(decisionChips([suffixes])[0].rows).toBeNull();
  });
});

describe('where a default comes from', () => {
  const merge: IDecision = {
    ...DAILY[1],
    library: 'pandas',
    version: '3.0.6'
  };
  const found: IDecision = {
    name: 'dropna',
    value: 'True',
    provenance: 'library_default',
    param: 'dropna',
    function: 'DataFrame.groupby',
    note: 'Rows whose key is missing are left out of the groups.',
    found: { by: null, library: 'pandas', version: '3.0.6' }
  };

  it('names the library and its version: the kernel read them for the list, and the model read them in the signature', () => {
    expect(libraryOf(merge)).toBe('pandas 3.0.6');
    expect(libraryOf(found)).toBe('pandas 3.0.6');
    expect(libraryOf({ ...merge, version: null })).toBe('pandas');
    // A decision that a notebook of an earlier version kept has neither.
    expect(libraryOf(DAILY[1])).toBeNull();
  });

  it('reads "default in pandas 3.0.6" for a library default, and the server\u2019s note for any other decision', () => {
    expect(sourceNote(merge, 'a library default')).toBe(
      'default in pandas 3.0.6'
    );
    expect(sourceNote(found, '')).toBe('default in pandas 3.0.6');
    // The library is not known: the server's note stands.
    expect(sourceNote(DAILY[1], 'a library default')).toBe('a library default');
    expect(sourceNote(DAILY[0], 'defaulted in energy.py:12')).toBe(
      'defaulted in energy.py:12'
    );
  });

  it('keeps the library, the reason and the model out of the chip\u2019s tooltip', () => {
    const [chip] = decisionChips([{ ...found, calls: [{ line: 3, col: 4 }] }]);
    expect(chip.tooltip.split('\n')).toEqual([
      'dropna = True',
      'parameter dropna of DataFrame.groupby, line 3'
    ]);
  });
});

/**
 * The chips of the three published analyses that the owner opened in
 * Whybook (design iteration 1.165), in the order that the kernel listed
 * them before it put the layout of a figure, the options that silence
 * warnings and the values that name what a call works on after the others.
 */
describe('the order of the chips of a card', () => {
  const value = (
    name: string,
    text: string,
    fn: string | null,
    provenance: IDecision['provenance'] = 'literal'
  ): IDecision => ({
    name,
    value: text,
    provenance,
    param: fn ? name : null,
    function: fn
  });
  const texts = (decisions: IDecision[]) =>
    decisions.map(decision => `${decision.name} ${decision.value}`);

  it('puts the layout of a figure after a value that changes a result', () => {
    const kept = [
      value('nrows', '2', 'subplots'),
      value('ncols', '1', 'subplots'),
      value('sharex', 'True', 'subplots'),
      value('MIN_READS', '100', null)
    ];
    expect(texts(inCardOrder(kept))).toEqual([
      'MIN_READS 100',
      'nrows 2',
      'ncols 1',
      'sharex True'
    ]);
  });

  it('puts the order of the result of lowess after the span and the quantile of the GC step of the ENCODE notebook', () => {
    const kept = [
      value('trim_m', '0.3', 'tmm_factors', 'defaulted'),
      value('trim_a', '0.05', 'tmm_factors', 'defaulted'),
      value('frac', '0.75', 'lowess'),
      value('return_sorted', 'False', 'lowess'),
      value('x2', '0', 'maximum'),
      value('q', '0.75', 'quantile')
    ];
    expect(texts(inCardOrder(kept))).toEqual([
      'trim_m 0.3',
      'trim_a 0.05',
      'frac 0.75',
      'x2 0',
      'q 0.75',
      'return_sorted False'
    ]);
  });

  it('puts the options that silence warnings last, also where a notebook kept them under __init__', () => {
    const kept = [
      value('divide', "'ignore'", '__init__'),
      value('invalid', "'ignore'", 'errstate'),
      value('method', "'pearson'", 'DataFrame.corr', 'library_default'),
      value('tolerance', '0.0001', 'combat', 'defaulted')
    ];
    expect(texts(inCardOrder(kept))).toEqual([
      "method 'pearson'",
      'tolerance 0.0001',
      "divide 'ignore'",
      "invalid 'ignore'"
    ]);
  });

  it('puts the checks of squareform after the methods of the clustering', () => {
    const kept = [
      value('checks', 'False', 'squareform'),
      value('method', "'pearson'", 'DataFrame.corr', 'library_default'),
      value('method', "'complete'", 'linkage')
    ];
    expect(texts(inCardOrder(kept))).toEqual([
      "method 'pearson'",
      "method 'complete'",
      'checks False'
    ]);
  });

  it('keeps the order of a card whose chips that name what a call works on already come last, as the read of the fetal gut table', () => {
    const kept = [
      value('header', "'infer'", 'pandas.read_csv', 'library_default'),
      value('skiprows', '1', 'read_csv'),
      value('index_col', '0', 'read_csv'),
      value('item', "'Taxonomy'", 'pop'),
      value('pat', "'OTU_'", 'startswith')
    ];
    expect(inCardOrder(kept)).toEqual(kept);
  });

  it('keeps a parameter of another function with the same name in its place', () => {
    const kept = [
      value('item', "'a'", 'get'),
      value('pat', "'x'", 'replace'),
      value('MIN_DAYS', '14', null)
    ];
    expect(inCardOrder(kept)).toEqual(kept);
  });
});

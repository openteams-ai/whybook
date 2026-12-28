import './fakes/quiet';

import type { ISharedCodeCell } from '@jupyter/ydoc';
import type { IStream } from '@jupyterlab/nbformat';

import { readAnswer } from '../model/answercomments';
import { TITLE_PAUSE } from '../model/celltitles';
import type { IEpiCellMeta } from '../tokens';
import type { IBench, IBenchCell } from './fakes/bench-fake';
import { benchModel, notebookOf } from './fakes/bench-fake';

/** An answer as Whybook Groundwork writes it, after a change of its first choice. */
const CHANGED = `### Which depot is the slowest?

<!-- answer a1 by claude-code, asked in the chat -->

**Assumes:**

- depot C writes hours *Changed from: delay is in minutes*
  <!-- was: delay is in minutes -->
  <!-- now
  - parcels.delay
  + parcels.delay * 60
  -->
- the typical delay is the median
  <!-- or: the typical delay is the mean
- delay.median()
+ delay.mean()
  -->`;

/** An answer that a person typed. */
const TYPED = `## How late are the parcels?

<!-- answer late-1 -->

* one row is one parcel`;

const answer = (id: string, source: string): IBenchCell => ({
  id,
  type: 'markdown',
  source
});

const code = (id: string, meta?: IEpiCellMeta, source = `${id} = 1`) => ({
  id,
  source,
  count: 1,
  meta: meta as Record<string, unknown> | undefined
});

/** The metadata that Groundwork writes into a code cell of an answer. */
const WRITTEN: IEpiCellMeta = {
  question: {
    id: 'groundwork:a1',
    text: 'Which depot is the slowest?',
    type: 'causal'
  },
  asked_by: 'user',
  written_by: 'agent',
  generated_by: { agent: 'claude-code', cost_usd: 0.1 },
  assumptions: [{ text: 'delay is in minutes', kind: 'data' }]
};

const cellOf = (cells: IBenchCell[], id: string) =>
  benchModel(cells).model.cell(id)!;

const texts = (cells: IBenchCell[], id: string) =>
  cellOf(cells, id).meta.assumptions?.map(({ text }) => text);

describe('readAnswer', () => {
  it('reads the question of the heading', () => {
    expect(readAnswer(CHANGED)!.question).toBe('Which depot is the slowest?');
  });

  it('reads the name of the agent', () => {
    expect(readAnswer(CHANGED)!.agent).toBe('claude-code');
  });

  it('reads the ways in use, without the comments', () => {
    expect(readAnswer(CHANGED)!.assumptions).toEqual([
      'depot C writes hours',
      'the typical delay is the median'
    ]);
  });

  it('reads the objections that nobody has resolved', () => {
    const source = [
      '### How many?',
      '<!-- answer a1 -->',
      '> Disputed by Codex: Rows are missing. <!-- dispute open -->',
      '> Resolved, was disputed by Pi: No. <!-- dispute resolved -->'
    ].join('\n\n');
    expect(readAnswer(source)!.assumptions).toEqual([
      'Disputed by Codex: Rows are missing.'
    ]);
  });

  it('names no agent for an answer that a person typed', () => {
    expect(readAnswer(TYPED)).toEqual({
      id: 'late-1',
      question: 'How late are the parcels?',
      assumptions: ['one row is one parcel'],
      kept: []
    });
  });

  it('reads the answer for one task of a question', () => {
    const source = '#### Is depot C late?\n\n<!-- task Depot C of a1 -->';
    expect(readAnswer(source)).toEqual({
      id: 'a1/Depot C',
      question: 'Is depot C late?',
      assumptions: [],
      kept: [],
      taskOf: 'a1'
    });
  });

  it('reads the name of the agent of a task', () => {
    const source = '#### A\n\n<!-- task A of a1 by claude-code -->';
    expect(readAnswer(source)).toMatchObject({
      id: 'a1/A',
      agent: 'claude-code'
    });
  });

  it('reads escaped characters as Markdown shows them', () => {
    const source = String.raw`### Is x\*y > \\$5?

<!-- answer a1 -->

- \_id\_ is in ${'`a\\_b`'}`;
    expect(readAnswer(source)).toMatchObject({
      question: 'Is x*y > $5?',
      assumptions: ['_id_ is in `a\\_b`']
    });
  });

  it('is null for a text without the comment', () => {
    expect(readAnswer('### How late are they?\n\n- one row is one')).toBeNull();
  });

  it('is null for a text without a heading', () => {
    expect(readAnswer('<!-- answer a1 -->\n\n- one row is one')).toBeNull();
  });
});

describe('The code below an answer without metadata', () => {
  it('has the question as its title', () => {
    const cell = cellOf([answer('q', TYPED), code('a')], 'a');
    expect(cell.title).toBe('How late are the parcels?');
  });

  it('counts the question once for two cells', () => {
    const { model } = benchModel([answer('q', TYPED), code('a'), code('b')]);
    expect(model.askedCounts().asked).toEqual([
      {
        id: 'groundwork:late-1',
        text: 'How late are the parcels?',
        type: 'descriptive'
      }
    ]);
  });

  it('has the assumptions of the text', () => {
    expect(texts([answer('q', TYPED), code('a')], 'a')).toEqual([
      'one row is one parcel'
    ]);
  });

  it('is of the agent that the comment names', () => {
    const { meta } = cellOf([answer('q', CHANGED), code('a')], 'a');
    expect([meta.written_by, meta.generated_by]).toEqual([
      'agent',
      { agent: 'claude-code' }
    ]);
  });

  it('is of the analyst when the comment names no agent', () => {
    const { meta } = cellOf([answer('q', TYPED), code('a')], 'a');
    expect(meta.written_by).toBeUndefined();
  });

  it('ends at the next text', () => {
    const cells = [
      answer('q', TYPED),
      code('a'),
      answer('t', 'Next.'),
      code('b')
    ];
    expect(cellOf(cells, 'b').meta.question).toBeUndefined();
  });

  it.each<[string, IEpiCellMeta]>([
    [
      'a cell with a question of its own',
      { question: { id: 'own:x', text: 'x?', type: 'model' } }
    ],
    ['a branch', { branch: { of: 'a', letter: 'b' } }],
    ["a cell of an agent's run", { agent: { run: 'r', step: 1 } }]
  ])('ends before %s', (_, meta) => {
    const cells = [answer('q', TYPED), code('a'), code('b', meta), code('c')];
    const { model } = benchModel(cells);
    const ids = model
      .cells()
      .filter(cell => cell.meta.question?.id === 'groundwork:late-1')
      .map(cell => cell.id);
    expect(ids).toEqual(['a']);
  });

  it.each([
    ['<!-- answer a1 by codex -->\n\nThe roads are full.'],
    ['<!-- answer a1 by codex -->\n\n- The roads are full.'],
    ['<!-- answer a1 -->\n\n<!-- tasks in depots\nA\nB\n-->']
  ])('is not of an answer in words or a split question: %j', text => {
    const source = `### Why are they late?\n\n${text}`;
    const cells = [answer('q', source), code('own')];
    expect(cellOf(cells, 'own').meta.question).toBeUndefined();
  });

  it('leaves out an empty cell', () => {
    const cells = [answer('q', TYPED), code('a'), code('b', undefined, '')];
    expect(cellOf(cells, 'b').meta.question).toBeUndefined();
  });

  it('shows the question instead of a title that a model gave before', () => {
    const title_note = { title: 'Lateness', key: 'k' };
    const cells = [answer('q', TYPED), code('a', { title_note })];
    expect(cellOf(cells, 'a').title).toBe('How late are the parcels?');
  });

  it('is not sent to the model that titles cells', () => {
    jest.useFakeTimers();
    const { model } = benchModel([answer('q', TYPED), code('a')]);
    jest.spyOn(model, 'aiReady').mockReturnValue(true);
    const titleCells = jest
      .spyOn(model.api, 'titleCells')
      .mockResolvedValue(undefined as any);
    model.cellTitles.edited('a');
    jest.advanceTimersByTime(TITLE_PAUSE);
    jest.useRealTimers();
    expect(titleCells).not.toHaveBeenCalled();
  });

  it('keeps its metadata as it is', () => {
    const { nb, model } = benchModel([answer('q', TYPED), code('a')]);
    model.cells();
    expect(nb.cells.get(1).getMetadata('whybook')).toBeUndefined();
  });

  it('follows an edit of the text', () => {
    const { nb, model } = benchModel([answer('q', TYPED), code('a')]);
    model.cells();
    nb.cells.get(0).sharedModel.setSource(TYPED.replace('one row', 'a row'));
    expect(model.cell('a')!.meta.assumptions).toEqual([
      { text: 'a row is one parcel', kind: 'data' }
    ]);
  });

  it('keeps its object when another cell changes', () => {
    const { nb, model } = benchModel([
      answer('q', TYPED),
      code('a'),
      answer('t', 'Next.')
    ]);
    const before = model.cell('a');
    nb.cells.get(2).sharedModel.setSource('Later.');
    expect(model.cell('a')).toBe(before);
  });
});

describe('An answer with comments and metadata', () => {
  const cells = [answer('q', CHANGED), code('a', WRITTEN), code('b')];

  it('has the question of the comments', () => {
    const edited = CHANGED.replace('is the slowest', 'causes the delays');
    const [first] = benchModel([
      answer('q', edited),
      code('a', WRITTEN)
    ]).model.codeCells();
    expect(first.meta.question!.text).toBe('Which depot causes the delays?');
  });

  it('keeps the type that the metadata gives to the same question', () => {
    expect(cellOf(cells, 'a').meta.question!.type).toBe('causal');
  });

  it('has the type of its new words after an edit', () => {
    const edited = CHANGED.replace('is the slowest', 'has missing values');
    const { question } = cellOf(
      [answer('q', edited), code('a', WRITTEN)],
      'a'
    ).meta;
    expect(question!.type).toBe('quality');
  });

  it('has the assumptions of the comments', () => {
    expect(texts(cells, 'a')).toEqual([
      'depot C writes hours',
      'the typical delay is the median'
    ]);
  });

  it('keeps what the metadata knows of the same agent', () => {
    expect(cellOf(cells, 'a').meta.generated_by!.cost_usd).toBe(0.1);
  });

  it('leaves out a cell that the metadata does not name', () => {
    expect(cellOf(cells, 'b').meta.question).toBeUndefined();
  });

  it('has the cells that name it in the metadata of Groundwork alone', () => {
    const content = notebookOf([answer('q', CHANGED), code('a'), code('b')]);
    content.cells[2].metadata = { groundwork: { answer_to: 'a1' } };
    const { model } = benchModel(content);
    expect(model.codeCells().map(cell => cell.meta.question?.id)).toEqual([
      undefined,
      'groundwork:a1'
    ]);
  });

  it('keeps the assumptions of code that a model wrote in Whybook since', () => {
    const meta: IEpiCellMeta = {
      ...WRITTEN,
      generated_by: { agent: 'openrouter', choice: 'remote' }
    };
    expect(texts([answer('q', CHANGED), code('a', meta)], 'a')).toEqual([
      'delay is in minutes'
    ]);
  });

  it('keeps the metadata when the text has no comment', () => {
    const plain = CHANGED.replace(/<!-- answer[^>]*-->/, '');
    expect(texts([answer('q', plain), code('a', WRITTEN)], 'a')).toEqual([
      'delay is in minutes'
    ]);
  });
});

describe('A cell that checks the assumptions of an answer', () => {
  /** What the answer assumes when its first code cell prints a text. */
  const checked = (text: string, comment = '') => {
    const content = notebookOf([
      answer(
        'q',
        `### How many?\n\n<!-- answer a1 -->\n\n- a row is a parcel${comment}`
      ),
      { id: 'check', outputs: [printed(text)] },
      { id: 'a' }
    ]);
    content.cells[1].metadata = { groundwork: { answer_to: 'a1' } };
    content.cells[2].metadata = { groundwork: { answer_to: 'a1' } };
    return benchModel(content);
  };

  const printed = (text: string): IStream => ({
    output_type: 'stream',
    name: 'stdout',
    text: `${text}\n`
  });

  const assumed = ({ model }: IBench) =>
    model.cell('a')!.meta.assumptions!.map(({ text }) => text);

  it.each([
    [
      'a row is a parcel: False (2 rows repeat)',
      'a row is a parcel (the data disagree: 2 rows repeat)'
    ],
    ['A row is a parcel: FALSE', 'a row is a parcel (the data disagree)'],
    [
      'a row is a parcel: False, 2 rows repeat.',
      'a row is a parcel (the data disagree: 2 rows repeat)'
    ],
    [
      '[2] "a row is a parcel: FALSE (2 rows repeat)"',
      'a row is a parcel (the data disagree: 2 rows repeat)'
    ],
    [
      'a row is a parcel: True (0 rows repeat)\na row is a parcel: False (2 rows repeat)',
      'a row is a parcel (the data disagree: 2 rows repeat)'
    ],
    [
      `a row is a parcel: False (${'depot, '.repeat(20)}2 rows)`,
      'a row is a parcel (the data disagree)'
    ],
    ['a row is a parcel: True (0 rows repeat)', 'a row is a parcel'],
    ['a column is a parcel: False', 'a row is a parcel']
  ])('gives the doubt in "%s"', (line, text) => {
    expect(assumed(checked(line))).toEqual([text]);
  });

  const LINE = 'a row is a parcel: False (2 rows repeat)';
  const KEPT = `\n  <!-- kept: ${LINE} -->`;

  it('says that the analyst keeps an assumption', () => {
    expect(assumed(checked(LINE, KEPT))).toEqual([
      'a row is a parcel (the data disagree: 2 rows repeat, kept by the analyst)'
    ]);
  });

  it('does not say so when the data give other numbers since', () => {
    expect(assumed(checked(LINE.replace('2', '9'), KEPT))).toEqual([
      'a row is a parcel (the data disagree: 9 rows repeat)'
    ]);
  });

  it('gives the doubt of its last run', () => {
    const bench = checked('a row is a parcel: False (2 rows repeat)');
    bench.model.cells();
    const cell = bench.nb.cells.get(1).sharedModel as ISharedCodeCell;
    cell.setOutputs([printed('a row is a parcel: True (0 rows repeat)')]);
    expect(assumed(bench)).toEqual(['a row is a parcel']);
  });
});

describe('The code for one task of a question', () => {
  /** As Groundwork writes it when the tasks are cells of the notebook. */
  const task = (name: string) => [
    answer(
      `text-${name}`,
      `#### ${name}\n\n<!-- task ${name} of s1 -->\n\n- ${name} is one depot`
    ),
    code(name, {
      question: { id: `groundwork:s1/${name}`, text: name },
      written_by: 'agent'
    } as IEpiCellMeta)
  ];
  const whole = answer(
    'q',
    '### Which depots are late?\n\n<!-- answer s1 by claude-code -->\n\n- one row is one parcel'
  );
  const cells = [whole, ...task('A'), ...task('B')];

  it('answers the whole question, which counts once', () => {
    expect(benchModel(cells).model.askedCounts().asked).toEqual([
      {
        id: 'groundwork:s1',
        text: 'Which depots are late?',
        type: 'descriptive'
      }
    ]);
  });

  it('has the assumptions of its task', () => {
    expect(texts(cells, 'B')).toEqual(['B is one depot']);
  });

  it('has the name of its task when the whole question is gone', () => {
    expect(cellOf(cells.slice(1), 'A').meta.question).toMatchObject({
      id: 'groundwork:s1/A',
      text: 'A'
    });
  });

  it('follows an edit of the whole question', () => {
    const { nb, model } = benchModel(cells);
    model.cells();
    const text = nb.cells.get(0).sharedModel;
    text.setSource(text.getSource().replace('late', 'slow'));
    expect(model.cell('A')!.title).toBe('Which depots are slow?');
  });
});

/**
 * An agent's run that works in a notebook it made (design iteration 1.69,
 * src/model/epimodel.ts): "Would I get the same results in R?" makes a
 * notebook beside the first with the R kernel, the first kernel writes the
 * frames to files, the cells run in the R notebook, and the comparison comes
 * back to the first notebook as a text cell. One run spans both notebooks:
 * the list of runs holds it for both, Stop stops it in the notebook where
 * its cell runs, and Remove takes the R notebook and the files away, with
 * Undo. The models of both notebooks are fakes over real notebook models,
 * and a fake host stands in for JupyterLab's commands.
 */
import './fakes/quiet';

import { Notification } from '@jupyterlab/apputils';
import type { ICodeCellModel } from '@jupyterlab/cells';
import type * as nbformat from '@jupyterlab/nbformat';

import type { IAgentEvent, IAgentRun } from '../model/agent';
import { cellType } from '../model/agent';
import type { IGuardEvent } from '../model/guard';
import { DEFAULT_GUARD } from '../model/guard';
import { AgentRuns } from '../model/runs';
import type { IFakeCell } from './fakes/model-fake';
import { fakeModel, settle, sources, until } from './fakes/model-fake';

const FIRST = 'pain_diary/pain_diary_cohort.ipynb';
const SECOND = 'pain_diary/pain_diary_cohort.R.ipynb';
const QUESTION = 'Would I get the same results in R?';

const IPYKERNEL = [
  'python',
  '-m',
  'ipykernel_launcher',
  '-f',
  '{connection_file}'
];
const XR = ['/opt/xeus-r/bin/xr', '-f', '{connection_file}'];
const SPECS = {
  python3: {
    name: 'python3',
    display_name: 'Python 3 (ipykernel)',
    language: 'python',
    argv: IPYKERNEL
  },
  xr: { name: 'xr', display_name: 'R 4.4.3 (xr)', language: 'R', argv: XR },
  'sas-licence-needed': {
    name: 'sas-licence-needed',
    display_name: 'SAS (licence needed)',
    language: 'sas',
    argv: ['python', '{resource_dir}/sas.py', '-f', '{connection_file}']
  }
};

/** The metadata of a kernelspec that runs in Whybook's sandbox. */
const IN_THE_SANDBOX = {
  metadata: { kernel_provisioner: { provisioner_name: 'kernel-sandbox' } }
};
/** The kernels of SPECS, and two kernels of Whybook's sandbox. */
const WITH_SANDBOX = {
  ...SPECS,
  'python3-sandboxed': {
    name: 'python3-sandboxed',
    display_name: 'Python 3 (sandboxed)',
    language: 'python',
    argv: IPYKERNEL,
    ...IN_THE_SANDBOX
  },
  'r-sandboxed': {
    name: 'r-sandboxed',
    display_name: 'R 4.4.3 (xr, sandboxed)',
    language: 'R',
    argv: XR,
    ...IN_THE_SANDBOX
  }
};
/** The kernels of SPECS and a sandboxed Python: R and SAS have no sandboxed kernel. */
const SANDBOXED_PYTHON_ONLY = {
  ...SPECS,
  'python3-sandboxed': WITH_SANDBOX['python3-sandboxed']
};

/** The session of a notebook whose kernel is `name`, and the server's kernelspecs. */
function session(
  name: string,
  language: string,
  kernelspecs: Record<string, unknown> = SPECS
) {
  return {
    session: {
      kernel: {
        name,
        interrupt: jest.fn(async () => undefined),
        info: Promise.resolve({ language_info: { name: language } })
      }
    },
    specsManager: { specs: { default: 'python3', kernelspecs } }
  };
}

/** The server's files: a folder's listing, and each file's content. */
function server(files: Record<string, string>) {
  const listing = (dir: string) =>
    Object.keys(files)
      .filter(path => path.slice(0, path.lastIndexOf('/')) === dir)
      .map(path => ({
        name: path.slice(path.lastIndexOf('/') + 1),
        type: path.endsWith('.ipynb') ? 'notebook' : 'file',
        size: files[path].length
      }));
  const dirs = () =>
    new Set(
      Object.keys(files).map(path => path.slice(0, path.lastIndexOf('/')))
    );
  return {
    files,
    get: jest.fn(async (path: string, options: { content?: boolean } = {}) => {
      if (path in files) {
        return {
          path,
          type: 'file',
          content: options.content ? files[path] : null
        };
      }
      if (dirs().has(path)) {
        return { path, type: 'directory', content: listing(path) };
      }
      throw new Error(`no file ${path}`);
    }),
    save: jest.fn(
      async (path: string, model: { type: string; content?: unknown }) => {
        if (model.type !== 'directory') {
          files[path] =
            typeof model.content === 'string'
              ? model.content
              : JSON.stringify(model.content);
        }
        return { path };
      }
    ),
    delete: jest.fn(async (path: string) => {
      delete files[path];
    })
  };
}

function output(cell: ICodeCellModel, value: nbformat.IOutput): void {
  cell.outputs.add(value);
}

/**
 * The first notebook, in Python, after Run all: [4] prints the weekly
 * means, and [5] the mixed model's estimates.
 */
function firstNotebook(
  runs: AgentRuns,
  contents: ReturnType<typeof server>,
  kernel: string,
  kernelspecs: Record<string, unknown>
) {
  const cells: IFakeCell[] = [
    { id: 'title', type: 'markdown', source: '# Pain diary cohort' },
    {
      id: 'weekly',
      count: 4,
      source:
        'weekly = diary.groupby(["treatment_arm", "week"]).pain_score.mean()\nweekly'
    },
    {
      id: 'lmm',
      count: 5,
      source:
        'lmm_fit = smf.mixedlm("pain_score ~ treatment_arm * month", model_data, groups="patient_id", re_formula="~month").fit()\nlmm_fit.params'
    }
  ];
  const { nb, model } = fakeModel(cells);
  output(nb.cells.get(1) as ICodeCellModel, {
    output_type: 'execute_result',
    execution_count: 4,
    metadata: {},
    data: {
      'text/plain': 'treatment_arm  week\nB              12      0.750694\n'
    }
  });
  output(nb.cells.get(2) as ICodeCellModel, {
    output_type: 'execute_result',
    execution_count: 5,
    metadata: {},
    data: {
      'text/plain':
        'treatment_arm[T.B]         -0.857\ntreatment_arm[T.B]:month   -0.318\n'
    }
  });
  Object.assign(model.context, {
    path: FIRST,
    sessionContext: session(kernel, 'python', kernelspecs),
    save: jest.fn(async () => undefined)
  });
  const written: Record<string, unknown>[] = [];
  model.bridge = {
    ...model.bridge,
    languageName: 'python',
    language: { label: 'Python', snippets: { write_frames: 'code' } },
    run: jest.fn(async (name: string, args: Record<string, unknown>) => {
      written.push({ name, args });
      const frames = args.frames as string[];
      contents.files[`pain_diary/from_python/${frames[0]}.csv`] = 'a,b\n1,2\n';
      return {
        folder: 'from_python',
        files: [
          {
            frame: frames[0],
            path: `from_python/${frames[0]}.csv`,
            format: 'csv',
            rows: 56,
            columns: [{ name: 'week', type: 'int64' }],
            existed: false
          }
        ],
        errors: frames
          .slice(1)
          .map(frame => ({ frame, error: `no variable named ${frame}` }))
      };
    })
  };
  model.aiReady = () => true;
  model._listed = async () => undefined;
  model._runs = runs;
  model._contentsManager = contents;
  model.settings.guard = { ...DEFAULT_GUARD };
  // The queue of the dialogs, which a model made by its constructor has.
  model._guardQueue = Promise.resolve();
  return { nb, model, written };
}

/** The notebook that the fake host makes: an empty notebook whose cells R runs, unless the run asked for Python. */
function secondNotebook(runs: AgentRuns, path: string, kernel = 'xr') {
  const { nb, model } = fakeModel([]);
  Object.assign(model.context, {
    path,
    sessionContext: session(kernel, kernel === 'xr' ? 'R' : 'python'),
    save: jest.fn(async () => undefined)
  });
  let count = 0;
  model.bridge = {
    ...model.bridge,
    languageName: 'R',
    language: { label: 'R', snippets: {} },
    run: jest.fn(async () => ({
      language: 'R 4.4.3',
      parquet: false,
      packages: ['base', 'stats']
    }))
  };
  // R runs a cell: the frame's means print, and lme4 is missing.
  model._run = async (cell: ICodeCellModel) => {
    cell.executionCount = ++count;
    if (cell.sharedModel.getSource().includes('lme4')) {
      output(cell, {
        output_type: 'error',
        ename: 'ERROR',
        evalue: "there is no package called 'lme4'",
        traceback: []
      });
      return { ok: false, error: "ERROR: there is no package called 'lme4'" };
    }
    output(cell, {
      output_type: 'execute_result',
      execution_count: count,
      metadata: {},
      data: { 'text/plain': '  arm week mean     \n1 B   12   0.750694444' }
    });
    return { ok: true, error: null };
  };
  model.refresh = async () => undefined;
  model._runs = runs;
  model._listedRuns = new WeakSet();
  return { nb, model };
}

/**
 * The first notebook with a host that makes the R notebook, and the run's
 * stream fed by the test. The first notebook's kernel is `kernel`, of the
 * server's `kernelspecs`. With `review`, the run is a review of the first
 * notebook instead of the question about R.
 */
async function asked(
  kernel = 'python3',
  kernelspecs: Record<string, unknown> = SPECS,
  review = false
) {
  const runs = new AgentRuns();
  const contents = server({
    [FIRST]: '{}',
    'pain_diary/prep.py': 'MIN_DAYS = 14\n',
    'pain_diary/diary.csv': 'patient_id,day,pain_score\n'
  });
  const files = contents.files;
  const first = firstNotebook(runs, contents, kernel, kernelspecs);
  let second: ReturnType<typeof secondNotebook> | null = null;
  let removed = false;
  const host = {
    create: jest.fn(async (options: { path: string; kernel?: string }) => {
      second = secondNotebook(runs, options.path, options.kernel);
      files[options.path] = '{}';
      return second.model;
    }),
    show: jest.fn(async () => undefined),
    modelOf: jest.fn((path: string) =>
      second && !removed && second.model.context.path === path
        ? second.model
        : null
    ),
    remove: jest.fn(async (path: string) => {
      removed = true;
      delete files[path];
    })
  };
  runs.host = host;
  const posted: Record<string, any>[] = [];
  const stream: {
    body: Record<string, any> | null;
    signal: AbortSignal | null;
    deliver: (event: IAgentEvent | Record<string, unknown>) => void;
    finish: () => void;
  } = {
    body: null,
    signal: null,
    deliver: () => undefined,
    finish: () => undefined
  };
  first.model.api = {
    agent: (
      body: Record<string, any>,
      onEvent: (event: unknown) => void,
      signal: AbortSignal
    ) => {
      stream.body = body;
      stream.signal = signal;
      stream.deliver = onEvent;
      return new Promise<void>((resolve, reject) => {
        stream.finish = resolve;
        signal.addEventListener('abort', () =>
          reject(new DOMException('The request was aborted', 'AbortError'))
        );
      });
    },
    agentResult: async (body: Record<string, any>) => {
      posted.push(body);
    },
    agentStop: jest.fn(async () => undefined)
  };
  const [question] = first.model.kernelQuestions();
  const ending = review
    ? first.model.askReview()
    : first.model.askInKernel(question);
  await until(() => stream.body !== null);
  stream.deliver({ type: 'started', run: 'r1', keep_local: false });
  await settle();
  const run = first.model.agentRuns[0] as IAgentRun;
  const tool = async (
    call: string,
    name: string,
    input: Record<string, unknown>
  ) => {
    const before = posted.length;
    stream.deliver({ type: 'tool', run: 'r1', call, name, input });
    await until(() => posted.length > before);
    return posted[posted.length - 1].result;
  };
  return {
    runs,
    files,
    first,
    second: () => second!,
    host,
    stream,
    posted,
    run,
    tool,
    ending,
    question,
    written: first.written
  };
}

describe('a review of the notebook by an agent', () => {
  const REVIEW = 'pain_diary_cohort.review.ipynb';
  /** A review that ran one check, before its findings. */
  const checked = async () => {
    const review = await asked('python3', SPECS, true);
    await review.tool('c1', 'new_notebook', {
      kernel: 'python3',
      name: REVIEW
    });
    await review.tool('c2', 'run_cell', {
      notebook: REVIEW,
      title: 'Week 12 without the patients of one week',
      code: 'weekly'
    });
    return review;
  };
  const FINDING = {
    question: 'Does the mean of week 12 depend on patients with one week?',
    cell: '[4]',
    choice: 'All patients',
    other: 'Patients with two weeks or more',
    estimate: 'mean pain, arm B, week 12',
    first: { cell: '[4]', value: '0.7507' },
    first_in: 'analyst',
    second: { cell: '[1]', value: '0.7507' },
    verdict: 'holds',
    why: 'Both means are equal.'
  };
  const finish = async (
    review: Awaited<ReturnType<typeof checked>>,
    findings: unknown[]
  ) => {
    review.stream.deliver({
      type: 'result',
      answer: 'The mean of [4] holds in Review [1].',
      cells: [],
      follow_up: [],
      model: 'openai/gpt-6-luna',
      provider: 'openrouter',
      cost_usd: 0.01,
      elapsed: 90,
      findings
    });
    review.stream.finish();
    await review.ending;
  };

  it('asks with the kernel of the notebook and a name that no file of the folder has', async () => {
    const { stream } = await asked('python3', SPECS, true);
    expect(stream.body!.review).toEqual({
      kernel: 'python3',
      display_name: 'Python 3 (ipykernel)',
      language: 'python',
      notebook: REVIEW
    });
    expect(stream.body!.compare).toBeUndefined();
  });

  it('sends the text cells of the notebook with its code', async () => {
    const { stream } = await asked('python3', SPECS, true);
    expect(stream.body!.notebook.cells[0]).toEqual({
      text: '# Pain diary cohort'
    });
    expect(stream.body!.notebook.cells[1].label).toBe('[4]');
  });

  it('sends the code of the cells once, and their titles beside it', async () => {
    const { stream } = await asked('python3', SPECS, true);
    expect(stream.body!.cells).toEqual(
      stream
        .body!.notebook.cells.slice(1)
        .map((cell: any) => `${cell.label} ${cell.title}`)
    );
  });

  it("adds no cell to the analyst's notebook", async () => {
    const review = await checked();
    const before = sources(review.first.nb);
    await finish(review, [FINDING]);
    expect(sources(review.first.nb)).toEqual(before);
  });

  it("keeps the findings with the run in the analyst's notebook, each number checked in its cell", async () => {
    const review = await checked();
    await finish(review, [FINDING]);
    const last = review.first.model.lastReview();
    expect(last.review.notebook).toBe(`pain_diary/${REVIEW}`);
    expect(last.review.findings).toHaveLength(1);
    expect(last.review.findings[0]).toMatchObject({
      cell_id: 'weekly',
      verdict: 'holds',
      first: { cell: '[4]', cell_id: 'weekly', in: 'analyst', found: true },
      second: {
        cell: '[1]',
        cell_id: review.second().nb.cells.get(2).id,
        in: 'review',
        found: true
      }
    });
  });

  it("writes the findings under the introduction of the review's notebook", async () => {
    const review = await checked();
    await finish(review, [FINDING]);
    const cells = sources(review.second().nb);
    expect(cells[0]).toContain('# Review of Pain diary cohort');
    expect(cells[1]).toContain('**Findings.**');
    expect(cells[1]).toContain('0.7507 (Review [1])');
  });

  it('names its cells "Review [1]", not by the language that both notebooks share', async () => {
    const { run } = await checked();
    expect(run.notebooks?.[0].label).toBe('Review');
  });

  it('is off while the data is kept on this machine', async () => {
    const { first } = await asked('python3', SPECS, true);
    expect(first.model.reviewOff()).toBeNull();
    first.model.settings.keepDataLocal = true;
    expect(first.model.reviewOff()).toContain('kept on this machine');
  });
});

describe('a run that answers in a notebook of its own', () => {
  it('asks with the kernels, the folder, the notebook with its outputs and the kernel it names', async () => {
    const { stream, question } = await asked();
    expect(question.text).toBe(QUESTION);
    expect(question.kernel.name).toBe('xr');
    const body = stream.body!;
    expect(body.compare).toEqual({
      kernel: 'xr',
      display_name: 'R 4.4.3 (xr)',
      language: 'R'
    });
    expect(body.kernels).toEqual([
      {
        name: 'python3',
        display_name: 'Python 3 (ipykernel)',
        language: 'python',
        sandboxed: false,
        current: true
      },
      {
        name: 'xr',
        display_name: 'R 4.4.3 (xr)',
        language: 'R',
        sandboxed: false
      },
      {
        name: 'sas-licence-needed',
        display_name: 'SAS (licence needed)',
        language: 'sas',
        sandboxed: false
      }
    ]);
    expect(body.files.map((file: { name: string }) => file.name)).toEqual([
      'pain_diary_cohort.ipynb',
      'prep.py',
      'diary.csv'
    ]);
    expect(body.notebook.name).toBe('pain_diary_cohort.ipynb');
    expect(
      body.notebook.cells.map((cell: { label: string }) => cell.label)
    ).toEqual(['[4]', '[5]']);
    expect(body.notebook.cells[1].outputs[0]).toContain('-0.318');
  });

  it('sends the code of the cells once, and their titles beside it', async () => {
    const { stream } = await asked();
    expect(stream.body!.cells).toEqual(
      stream.body!.notebook.cells.map(
        (cell: any) => `${cell.label} ${cell.title}`
      )
    );
  });

  it('makes the notebook beside the first with the kernel, and writes its first cell', async () => {
    const { tool, host, second, run, runs } = await asked();
    const made = await tool('c1', 'new_notebook', {
      kernel: 'xr',
      name: 'pain_diary_cohort.R.ipynb',
      why: 'the same analysis in R'
    });
    expect(host.create).toHaveBeenCalledWith({
      path: SECOND,
      kernel: 'xr',
      beside: FIRST
    });
    expect(made).toEqual({
      status: 'ok',
      notebook: 'pain_diary_cohort.R.ipynb',
      kernel: 'R 4.4.3 (xr)',
      language: 'R',
      version: 'R 4.4.3',
      sandboxed: false,
      parquet: false,
      packages: ['base', 'stats']
    });
    const { nb } = second();
    expect(nb.getMetadata('kernelspec')).toEqual({
      name: 'xr',
      display_name: 'R 4.4.3 (xr)',
      language: 'R'
    });
    expect(nb.cells.length).toBe(1);
    const intro = nb.cells.get(0);
    expect(intro.type).toBe('markdown');
    expect(intro.sharedModel.getSource()).toContain(
      `Whybook's agent made this notebook for the question "${QUESTION}", asked in pain_diary_cohort.ipynb.`
    );
    expect((intro.getMetadata('whybook') as any).written_by).toBe('agent');
    expect(run.notebooks?.[0]).toMatchObject({
      path: SECOND,
      kernel: 'xr',
      intro: intro.id,
      parquet: false
    });
    // The list of runs holds the run for both notebooks.
    expect(runs.of(nb)).toHaveLength(1);
    // The R notebook's view shows the run in a line under its first cell.
    second().model._onRuns();
    const strip = second().model.strips.get(intro.id);
    expect(strip.agent).toBe(run);
    expect(strip.elsewhere).toBe(FIRST);
  });

  it('refuses a kernel that is not there, and a name that is taken', async () => {
    const { tool, host } = await asked();
    expect(
      await tool('c1', 'new_notebook', { kernel: 'julia', name: 'x.ipynb' })
    ).toEqual({
      status: 'refused',
      reason: 'no kernel named julia: choose one of "kernels"'
    });
    expect(
      await tool('c3', 'new_notebook', { kernel: 'xr', name: 'prep.py.ipynb' })
    ).toMatchObject({ status: 'ok' });
    expect(host.create).toHaveBeenCalledTimes(1);
  });

  it("runs the agent's cells in the notebook it names, and writes the frames there from the first kernel", async () => {
    const { tool, first, second, run, written } = await asked();
    await tool('c1', 'new_notebook', {
      kernel: 'xr',
      name: 'pain_diary_cohort.R.ipynb'
    });
    const shared = await tool('c2', 'share_frames', {
      frames: ['weekly', 'nope'],
      notebook: 'pain_diary_cohort.R.ipynb'
    });
    expect(written).toEqual([
      {
        name: 'write_frames',
        args: {
          frames: ['weekly', 'nope'],
          folder: 'from_python',
          format: 'csv'
        }
      }
    ]);
    expect(shared).toEqual({
      status: 'ok',
      folder: 'from_python',
      files: [
        {
          frame: 'weekly',
          path: 'from_python/weekly.csv',
          format: 'csv',
          rows: 56,
          columns: [{ name: 'week', type: 'int64' }]
        }
      ],
      errors: [{ frame: 'nope', error: 'no variable named nope' }]
    });
    expect(run.frames).toEqual([
      { path: 'pain_diary/from_python/weekly.csv', existed: false }
    ]);
    const before = sources(first.nb);
    const ran = await tool('c3', 'run_cell', {
      notebook: 'pain_diary_cohort.R.ipynb',
      title: 'Weekly means',
      code: 'weekly <- read.csv("from_python/weekly.csv")\nweekly'
    });
    expect(ran).toMatchObject({ status: 'ok', cell: '[1]' });
    expect(ran.outputs[0].text).toContain('0.750694444');
    // The first notebook has no new cell; the R notebook has the cell.
    expect(sources(first.nb)).toEqual(before);
    expect(sources(second().nb)[1]).toBe(
      'weekly <- read.csv("from_python/weekly.csv")\nweekly'
    );
    const failed = await tool('c4', 'run_cell', {
      notebook: 'pain_diary_cohort.R.ipynb',
      title: 'The mixed model',
      code: 'library(lme4)'
    });
    expect(failed).toMatchObject({
      status: 'error',
      error: "ERROR: there is no package called 'lme4'"
    });
    expect(run.steps.map(step => [step.tool, step.notebook ?? null])).toEqual([
      ['new_notebook', SECOND],
      ['share_frames', null],
      ['run_cell', SECOND],
      ['run_cell', SECOND]
    ]);
    // A notebook that the run did not make is no place for a cell.
    expect(
      await tool('c5', 'run_cell', { notebook: 'other.ipynb', code: 'x' })
    ).toEqual({
      status: 'error',
      error: 'no notebook other.ipynb in this run: make it with new_notebook'
    });
  });

  it('refuses to write frames from a kernel whose language has no program to write them, as SAS', async () => {
    const { tool, first } = await asked();
    await tool('c1', 'new_notebook', {
      kernel: 'xr',
      name: 'pain_diary_cohort.R.ipynb'
    });
    first.model.bridge = {
      ...first.model.bridge,
      languageName: 'sas',
      language: { label: 'SAS', snippets: {} }
    };
    expect(
      await tool('c2', 'share_frames', {
        frames: ['weekly'],
        notebook: 'pain_diary_cohort.R.ipynb'
      })
    ).toEqual({
      status: 'refused',
      reason:
        'the kernel of pain_diary_cohort.ipynb cannot write files: it runs SAS. Port the reading of the data from its code.'
    });
  });

  it('brings the comparison back as a text cell of the first notebook, checked and marked', async () => {
    const { tool, first, second, run, stream, ending } = await asked();
    await tool('c1', 'new_notebook', {
      kernel: 'xr',
      name: 'pain_diary_cohort.R.ipynb'
    });
    await tool('c2', 'run_cell', {
      notebook: 'pain_diary_cohort.R.ipynb',
      title: 'Weekly means',
      code: 'weekly'
    });
    await tool('c3', 'run_cell', {
      notebook: 'pain_diary_cohort.R.ipynb',
      title: 'The mixed model',
      code: 'library(lme4)\nlmer(pain_score ~ treatment_arm * month + (month | patient_id), model_data)'
    });
    stream.deliver({
      type: 'result',
      answer: 'The weekly means agree; R [2] did not run: no lme4.',
      cells: [],
      follow_up: [],
      model: 'claude-opus-5-5',
      provider: 'anthropic',
      cost_usd: 0.12,
      elapsed: 40,
      comparison: {
        rows: [
          {
            estimate: 'mean pain, week 12, arm B',
            first: { cell: '[4]', value: '0.7507' },
            second: { cell: '[1]', value: '0.7507' }
          },
          {
            estimate: 'arm B × month',
            first: { cell: '[5]', value: '-0.318' },
            second: { cell: '[2]', value: '' },
            note: 'lme4 is not installed'
          }
        ],
        missing: ['lme4']
      }
    });
    stream.finish();
    await ending;
    const last = first.nb.cells.get(first.nb.cells.length - 1);
    expect(last.type).toBe('markdown');
    const text = last.sharedModel.getSource();
    expect(text.split('\n')[0]).toBe(`## ${QUESTION}`);
    expect(text).toContain(
      '| mean pain, week 12, arm B | 0.7507 ([4]) | 0.7507 (R [1]) | 0 |'
    );
    expect(text).toContain(
      '| arm B × month | −0.318 ([5]) | no result: lme4 is not installed |  |'
    );
    // The cells fit a mixed model with a formula, and draw nothing at random.
    expect(text).toContain('- **The degrees of freedom of a mixed model.**');
    expect(text).not.toContain('- **Random draws.**');
    expect(text).toContain('**Missing in R 4.4.3 (xr):** lme4.');
    const meta = last.getMetadata('whybook') as any;
    expect(meta.written_by).toBe('agent');
    expect(meta.agent.run).toBe('r1');
    expect(meta.generated_by.model).toBe('claude-opus-5-5');
    expect(run.comparison?.rows[0].second.found).toBe(true);
    // The strip of the question goes with the text.
    expect(first.model.strips.get(last.id)?.agent).toBe(run);
    // Each notebook keeps the run: the first with its text cell, the R
    // notebook with the cells it wrote there, its first text included.
    const firstRecord = (first.nb.getMetadata('whybook') as any).agent_runs.r1;
    expect(firstRecord).toMatchObject({
      cells: [last.id],
      cost_usd: 0.12,
      state: 'done'
    });
    const secondRecord = (second().nb.getMetadata('whybook') as any).agent_runs
      .r1;
    expect(secondRecord.cells).toHaveLength(3);
    expect(second().model.context.save).toHaveBeenCalled();
    expect(run.state).toBe('done');
  });

  it("gives each cell in the R notebook the type of its own step, and the question's type to the cell that holds the answer", async () => {
    const { tool, second, stream, ending } = await asked();
    await tool('c1', 'new_notebook', {
      kernel: 'xr',
      name: 'pain_diary_cohort.R.ipynb'
    });
    const steps = [
      [
        'Read the weekly means',
        'weekly <- read.csv("from_python/weekly.csv")\nweekly'
      ],
      [
        'Count missing weeks per arm',
        'table(weekly$treatment_arm, is.na(weekly$pain_score))'
      ],
      ['Mean pain, arm B, week 12', 'weekly[weekly$week == 12, ]']
    ];
    for (const [index, [title, code]] of steps.entries()) {
      await tool(`c${index + 2}`, 'run_cell', {
        notebook: 'pain_diary_cohort.R.ipynb',
        title,
        code
      });
    }
    const types = () =>
      second()
        .model.codeCells()
        .map((cell: any) => [cell.label, cellType(cell.meta)]);
    expect(types()).toEqual([
      ['[1]', 'descriptive'],
      ['[2]', 'quality'],
      ['[3]', 'descriptive']
    ]);
    stream.deliver({
      type: 'result',
      answer: 'The weekly means agree: 0.7507 in [4] and in R [3].',
      // [1] alone is a cell of the first notebook, where the run has no
      // cell [1]: R [1] keeps its own type.
      cells: ['R [3]', '[1]'],
      follow_up: [],
      model: 'claude-opus-5-5',
      provider: 'anthropic',
      cost_usd: 0.1,
      elapsed: 30
    });
    stream.finish();
    await ending;
    expect(types()).toEqual([
      ['[1]', 'descriptive'],
      ['[2]', 'quality'],
      ['[3]', 'model']
    ]);
    // The R notebook counts the question once, as a model check.
    const { asked: counted } = second().model.askedCounts();
    expect(
      counted.map((question: any) => [question.text, question.type])
    ).toEqual([[QUESTION, 'model']]);
  });

  it('stops the run where its cell runs: a Python kernel is interrupted, an R kernel is not', async () => {
    const { first, second, tool, run } = await asked();
    await tool('c1', 'new_notebook', {
      kernel: 'xr',
      name: 'pain_diary_cohort.R.ipynb'
    });
    run.steps = [
      ...run.steps,
      {
        call: 'c2',
        tool: 'run_cell',
        title: 'A long fit',
        why: '',
        cells: [],
        notebook: SECOND,
        state: 'running',
        error: null
      }
    ];
    first.model.stopAgent(run);
    expect(
      second().model.sessionContext.session.kernel.interrupt
    ).not.toHaveBeenCalled();
    expect(
      first.model.sessionContext.session.kernel.interrupt
    ).not.toHaveBeenCalled();
    expect(run.state).toBe('stopped');
    expect(first.model.api.agentStop).toHaveBeenCalledWith('r1');
    // A cell of the run in the Python notebook is interrupted, as before.
    run.state = 'working';
    run.steps[run.steps.length - 1].notebook = undefined;
    first.model.stopAgent(run);
    expect(
      first.model.sessionContext.session.kernel.interrupt
    ).toHaveBeenCalled();
  });

  it('removes the R notebook, the frames and the text cell, and Undo puts them back', async () => {
    const { tool, first, second, run, stream, ending, host, files } =
      await asked();
    await tool('c1', 'new_notebook', {
      kernel: 'xr',
      name: 'pain_diary_cohort.R.ipynb'
    });
    await tool('c2', 'share_frames', {
      frames: ['weekly'],
      notebook: 'pain_diary_cohort.R.ipynb'
    });
    await tool('c3', 'run_cell', {
      notebook: 'pain_diary_cohort.R.ipynb',
      title: 'Weekly means',
      code: 'weekly'
    });
    stream.deliver({
      type: 'result',
      answer: 'They agree.',
      cells: [],
      follow_up: [],
      model: 'claude-opus-5-5',
      cost_usd: 0.1,
      elapsed: 20,
      comparison: { rows: [] }
    });
    stream.finish();
    await ending;
    const rNotebook = second().nb.toJSON();
    const cellsBefore = sources(first.nb);
    const emit = jest.spyOn(Notification, 'emit');
    await first.model.discardAgent(run);
    expect(host.remove).toHaveBeenCalledWith(SECOND);
    await until(() => !('pain_diary/from_python/weekly.csv' in files));
    expect(files).not.toHaveProperty(['pain_diary/from_python/weekly.csv']);
    expect(sources(first.nb)).toEqual(cellsBefore.slice(0, -1));
    const [message, , options] = emit.mock.calls[
      emit.mock.calls.length - 1
    ] as [
      string,
      unknown,
      { actions: { label: string; callback: () => void }[] }
    ];
    expect(message).toBe(
      `Removed the cell, pain_diary_cohort.R.ipynb and 1 file that the agent added for "${QUESTION}".`
    );
    options.actions[0].callback();
    await until(() => host.show.mock.calls.length > 0);
    expect(sources(first.nb)).toEqual(cellsBefore);
    expect(JSON.parse(files[SECOND])).toEqual(rNotebook);
    expect(files['pain_diary/from_python/weekly.csv']).toBe('a,b\n1,2\n');
    expect(host.show).toHaveBeenCalledWith(SECOND, null, false);
    emit.mockRestore();
  });

  it("removes from the R notebook's view through the view that runs the run", async () => {
    const { tool, second, run, stream, ending, runs } = await asked();
    await tool('c1', 'new_notebook', {
      kernel: 'xr',
      name: 'pain_diary_cohort.R.ipynb'
    });
    stream.deliver({
      type: 'result',
      answer: 'a',
      cells: [],
      model: 'm',
      cost_usd: 0
    });
    stream.finish();
    await ending;
    const discard = jest.fn(async () => undefined);
    runs.entry(run)!.discard = discard;
    await second().model.discardAgent(run, true);
    expect(discard).toHaveBeenCalledWith(true);
  });
});

/**
 * The agent of a notebook whose kernel runs in Whybook's sandbox: its code
 * stays there when the language has a sandboxed kernel, so the notebook that
 * it makes has a kernel of the sandbox.
 */
describe('the agent of a sandboxed notebook', () => {
  it('is refused a kernel outside the sandbox, with the sandboxed kernel of its language', async () => {
    const { tool, host, first } = await asked(
      'python3-sandboxed',
      WITH_SANDBOX
    );
    const ask = jest.fn(async () => true);
    first.model._sandboxDialog = ask;
    expect(
      await tool('c1', 'new_notebook', {
        kernel: 'xr',
        name: 'pain_diary_cohort.R.ipynb'
      })
    ).toEqual({
      status: 'refused',
      reason:
        "xr runs outside the sandbox, and the analyst's notebook runs in it: choose r-sandboxed, the sandboxed kernel of R"
    });
    expect(ask).not.toHaveBeenCalled();
    expect(host.create).not.toHaveBeenCalled();
  });

  it('compares the languages of the kernels without regard to case', async () => {
    const { tool } = await asked('python3-sandboxed', {
      ...WITH_SANDBOX,
      ir: {
        name: 'ir',
        display_name: 'R (IRkernel)',
        language: 'r',
        argv: [
          'R',
          '--slave',
          '-e',
          'IRkernel::main()',
          '--args',
          '{connection_file}'
        ]
      }
    });
    expect(
      await tool('c1', 'new_notebook', {
        kernel: 'ir',
        name: 'pain_diary_cohort.R.ipynb'
      })
    ).toEqual({
      status: 'refused',
      reason:
        "ir runs outside the sandbox, and the analyst's notebook runs in it: choose r-sandboxed, the sandboxed kernel of R"
    });
  });

  it('makes a notebook with a kernel of the sandbox', async () => {
    const { tool, host } = await asked('python3-sandboxed', WITH_SANDBOX);
    expect(
      await tool('c1', 'new_notebook', {
        kernel: 'r-sandboxed',
        name: 'pain_diary_cohort.R.ipynb'
      })
    ).toMatchObject({ status: 'ok', sandboxed: true });
    expect(host.create).toHaveBeenCalledWith({
      path: SECOND,
      kernel: 'r-sandboxed',
      beside: FIRST
    });
  });
});

/**
 * The agent of a sandboxed notebook that asks for a kernel of a language
 * with no sandboxed kernel (design iteration 1.155): the analyst is asked
 * before the kernel starts outside the sandbox, whatever the review guard's
 * mode, and "Don't start" refuses the step.
 */
describe('the agent of a sandboxed notebook, for a language with no sandboxed kernel', () => {
  const MAKE = { kernel: 'xr', name: 'pain_diary_cohort.R.ipynb' };
  const NOT_STARTED =
    'the analyst did not start xr, a kernel outside the sandbox: finish with what you have, and say in the answer that the comparison needs a sandboxed kernel of R';

  it('asks the analyst once, with the kernel and its language', async () => {
    const { tool, first } = await asked(
      'python3-sandboxed',
      SANDBOXED_PYTHON_ONLY
    );
    const ask = jest.fn(async () => false);
    first.model._sandboxDialog = ask;
    await tool('c1', 'new_notebook', MAKE);
    expect(ask.mock.calls).toEqual([
      [
        {
          kernel: 'xr',
          displayName: 'R 4.4.3 (xr)',
          language: 'R',
          guarded: true
        }
      ]
    ]);
  });

  it.each([
    ['at ask', { mode: 'ask' }, null, true],
    ['at reject', { mode: 'reject' }, null, true],
    ['off', { mode: 'none' }, null, false],
    ['at ask without the execution guard', { execution: false }, null, false],
    ['fixed by the server', { mode: 'none', execution: false }, 'reject', true]
  ])('asks with the review guard %s', async (_, guard, fixed, guarded) => {
    const { tool, first } = await asked(
      'python3-sandboxed',
      SANDBOXED_PYTHON_ONLY
    );
    Object.assign(first.model.settings.guard, guard);
    first.model.status = fixed ? { review_guard: fixed } : null;
    const ask = jest.fn(async () => false);
    first.model._sandboxDialog = ask;
    await tool('c1', 'new_notebook', MAKE);
    expect(ask.mock.calls).toEqual([[expect.objectContaining({ guarded })]]);
  });

  it('says in its step that it waits for the analyst while the dialog is open', async () => {
    const { tool, first, run } = await asked(
      'python3-sandboxed',
      SANDBOXED_PYTHON_ONLY
    );
    let answer: (start: boolean) => void = () => undefined;
    const ask = jest.fn(
      () =>
        new Promise<boolean>(resolve => {
          answer = resolve;
        })
    );
    first.model._sandboxDialog = ask;
    const made = tool('c1', 'new_notebook', MAKE);
    await until(() => ask.mock.calls.length > 0);
    const waiting = { title: run.steps[0]?.title, state: run.steps[0]?.state };
    answer(false);
    await made;
    expect(waiting).toEqual({
      title: 'Waiting for your answer: start R 4.4.3 (xr) outside the sandbox?',
      state: 'running'
    });
  });

  it('refuses the step on "Don\'t start", with the words for the agent', async () => {
    const { tool, first, run, host } = await asked(
      'python3-sandboxed',
      SANDBOXED_PYTHON_ONLY
    );
    first.model._sandboxDialog = jest.fn(async () => false);
    expect(await tool('c1', 'new_notebook', MAKE)).toEqual({
      status: 'refused',
      reason: NOT_STARTED
    });
    expect(run.steps.map(step => [step.state, step.error])).toEqual([
      ['error', NOT_STARTED]
    ]);
    expect(host.create).not.toHaveBeenCalled();
  });

  it('names the analysis in the language for a question that is no comparison', async () => {
    const { tool, first, run } = await asked(
      'python3-sandboxed',
      SANDBOXED_PYTHON_ONLY
    );
    run.compare = null;
    first.model._sandboxDialog = jest.fn(async () => false);
    expect(await tool('c1', 'new_notebook', MAKE)).toEqual({
      status: 'refused',
      reason:
        'the analyst did not start xr, a kernel outside the sandbox: finish with what you have, and say in the answer that the analysis in R needs a sandboxed kernel of R'
    });
  });

  it('makes the notebook on "Start outside the sandbox"', async () => {
    const { tool, first, host } = await asked(
      'python3-sandboxed',
      SANDBOXED_PYTHON_ONLY
    );
    first.model._sandboxDialog = jest.fn(async () => true);
    expect(await tool('c1', 'new_notebook', MAKE)).toMatchObject({
      status: 'ok',
      kernel: 'R 4.4.3 (xr)',
      sandboxed: false
    });
    expect(host.create).toHaveBeenCalledWith({
      path: SECOND,
      kernel: 'xr',
      beside: FIRST
    });
  });

  it('asks once in a run: a second call after "Don\'t start" opens no dialog', async () => {
    const { tool, first, host } = await asked(
      'python3-sandboxed',
      SANDBOXED_PYTHON_ONLY
    );
    const ask = jest.fn(async () => false);
    first.model._sandboxDialog = ask;
    await tool('c1', 'new_notebook', MAKE);
    expect(await tool('c2', 'new_notebook', MAKE)).toEqual({
      status: 'refused',
      reason: NOT_STARTED
    });
    expect(ask).toHaveBeenCalledTimes(1);
    expect(host.create).not.toHaveBeenCalled();
  });

  it('makes no notebook when the run ended while the dialog was open', async () => {
    const { tool, first, run, host } = await asked(
      'python3-sandboxed',
      SANDBOXED_PYTHON_ONLY
    );
    let answer: (start: boolean) => void = () => undefined;
    const ask = jest.fn(
      () =>
        new Promise<boolean>(resolve => {
          answer = resolve;
        })
    );
    first.model._sandboxDialog = ask;
    // A run that ended posts no result, so the step tells what happened.
    void tool('c1', 'new_notebook', MAKE).catch(() => undefined);
    await until(() => ask.mock.calls.length > 0);
    run.state = 'stopped';
    answer(true);
    await until(() => run.steps[0]?.state === 'error');
    expect(run.steps[0].error).toBe(
      'the run ended before the analyst answered'
    );
    expect(host.create).not.toHaveBeenCalled();
  });

  it('starts no kernel outside the sandbox without a dialog to ask', async () => {
    const { tool, host } = await asked(
      'python3-sandboxed',
      SANDBOXED_PYTHON_ONLY
    );
    expect(await tool('c1', 'new_notebook', MAKE)).toEqual({
      status: 'refused',
      reason: NOT_STARTED
    });
    expect(host.create).not.toHaveBeenCalled();
  });

  it("opens no dialog over the review guard's question", async () => {
    const { tool, first, run } = await asked(
      'python3-sandboxed',
      SANDBOXED_PYTHON_ONLY
    );
    let release: (answer: { answer: 'stop'; note: string }) => void = () =>
      undefined;
    first.model._guardDialog = jest.fn(
      () =>
        new Promise(resolve => {
          release = resolve;
        })
    );
    const ask = jest.fn(async () => false);
    first.model._sandboxDialog = ask;
    const event: IGuardEvent = {
      type: 'guard',
      id: 'g1',
      guard: 'execution',
      what: 'a cell',
      decision: 'ask',
      flags: [],
      reason: 'runs a shell command',
      text: '!ls',
      masked: null,
      sandboxed: true,
      choices: ['run', 'stop']
    };
    const guardAnswered = first.model._askGuard(event);
    const made = tool('c1', 'new_notebook', MAKE);
    await until(() => run.steps[0]?.title.startsWith('Waiting') ?? false);
    await settle();
    const whileTheGuardAsks = ask.mock.calls.length;
    release({ answer: 'stop', note: '' });
    await guardAnswered;
    await made;
    expect([whileTheGuardAsks, ask.mock.calls.length]).toEqual([0, 1]);
  });
});

describe('the agent of a notebook outside the sandbox', () => {
  it('asks the analyst nothing for a kernel outside the sandbox', async () => {
    const { tool, first } = await asked('python3', SANDBOXED_PYTHON_ONLY);
    const ask = jest.fn(async () => false);
    first.model._sandboxDialog = ask;
    expect(
      await tool('c1', 'new_notebook', {
        kernel: 'xr',
        name: 'pain_diary_cohort.R.ipynb'
      })
    ).toMatchObject({ status: 'ok', sandboxed: false });
    expect(ask).not.toHaveBeenCalled();
  });

  it('makes a notebook with a kernel outside the sandbox', async () => {
    const { tool, host } = await asked('python3', WITH_SANDBOX);
    expect(
      await tool('c1', 'new_notebook', {
        kernel: 'xr',
        name: 'pain_diary_cohort.R.ipynb'
      })
    ).toMatchObject({ status: 'ok', sandboxed: false });
    expect(host.create).toHaveBeenCalledWith({
      path: SECOND,
      kernel: 'xr',
      beside: FIRST
    });
  });
});

/**
 * The files that share_frames keeps for Remove, which deletes them: the
 * kernel names each file that it wrote, and the kernel may run code of
 * someone else.
 */
describe('the files of the frames that a run wrote', () => {
  /** The kernel's answer to write_frames: one file, at `path`. */
  function wrote(path: string) {
    return jest.fn(async () => ({
      folder: 'from_python',
      files: [
        {
          frame: 'weekly',
          path,
          format: 'csv',
          rows: 56,
          columns: [{ name: 'week', type: 'int64' }],
          existed: false
        }
      ],
      errors: []
    }));
  }

  it('keeps no file outside the frames that were asked for', async () => {
    const { tool, first, run } = await asked();
    await tool('c1', 'new_notebook', {
      kernel: 'xr',
      name: 'pain_diary_cohort.R.ipynb'
    });
    first.model.bridge.run = wrote('../other/victim.csv');
    const shared = await tool('c2', 'share_frames', {
      frames: ['weekly'],
      notebook: 'pain_diary_cohort.R.ipynb'
    });
    expect(run.frames ?? []).toEqual([]);
    expect(shared).toMatchObject({ status: 'refused' });
  });

  it('keeps no file of a frame whose name leaves the folder', async () => {
    const { tool, first, run } = await asked();
    await tool('c1', 'new_notebook', {
      kernel: 'xr',
      name: 'pain_diary_cohort.R.ipynb'
    });
    first.model.bridge.run = wrote('from_python/../../victim.csv');
    const shared = await tool('c2', 'share_frames', {
      frames: ['../../victim'],
      notebook: 'pain_diary_cohort.R.ipynb'
    });
    expect(run.frames ?? []).toEqual([]);
    expect(shared).toMatchObject({ status: 'refused' });
  });

  it('keeps the file of a frame that was asked for', async () => {
    const { tool, first, run } = await asked();
    await tool('c1', 'new_notebook', {
      kernel: 'xr',
      name: 'pain_diary_cohort.R.ipynb'
    });
    first.model.bridge.run = wrote('from_python/weekly.csv');
    expect(
      await tool('c2', 'share_frames', {
        frames: ['weekly'],
        notebook: 'pain_diary_cohort.R.ipynb'
      })
    ).toMatchObject({ status: 'ok' });
    expect(run.frames).toEqual([
      { path: 'pain_diary/from_python/weekly.csv', existed: false }
    ]);
  });
});

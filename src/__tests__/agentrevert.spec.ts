/**
 * Remove of an agent's run, and its Undo, write a module's text back over
 * the module (src/model/epimodel.ts, _revertFiles and _rewriteFiles). The
 * contents API follows a link that a kernel put in the module's place after
 * the run, so the text goes through the server's route, which follows none,
 * as the agent's own writes do. A server without the route gets it through
 * the contents API.
 */
import './fakes/quiet';

import { Notification } from '@jupyterlab/apputils';

import type { IAgentRun } from '../model/agent';
import { RequestError } from '../request';
import { fakeModel, settle } from './fakes/model-fake';

/** The text that the run wrote into helpers.py. */
const RUN_TEXT =
  '# Written by AI\ndef weekly(d):\n    return d.resample("W").mean()\n';
/** The text of helpers.py before the run. */
const EARLIER_TEXT = 'def weekly(d):\n    return d\n';

const LINK = 'helpers.py is a link or not a regular file';

/** The route's error answer, as requestAPI throws it. */
function answered(status: number, message: string): RequestError {
  return new RequestError(
    new Response(JSON.stringify({ message }), { status }),
    message,
    { message }
  );
}

/** A run that wrote helpers.py, which held `previous` before it, or was no file. */
function agentRun(previous: string | null): IAgentRun {
  return {
    id: 'r1',
    stripId: 'c1',
    question: 'How does pain change by week?',
    anchor: 'c1',
    state: 'done',
    steps: [
      {
        call: 'call-1',
        tool: 'write_file',
        title: 'Wrote helpers.py',
        why: '',
        cells: [],
        file: {
          path: 'helpers.py',
          name: 'helpers.py',
          lines: 3,
          content: RUN_TEXT,
          previous,
          previousRecord: null
        },
        state: 'done',
        error: null
      }
    ],
    notes: [],
    thinking: null,
    answer: null,
    answerCells: [],
    followUp: [],
    by: null,
    costUsd: null,
    error: null,
    started: 0,
    keepLocal: false
  };
}

/**
 * A view of n.ipynb, on JupyterLab's own drive, whose run wrote helpers.py
 * over `previous`. The disk holds what the contents API and the route read
 * and write; the route refuses with `refusal` when it is given.
 */
function withRun(previous: string | null, refusal: RequestError | null) {
  const disk = new Map([['helpers.py', RUN_TEXT]]);
  const { model } = fakeModel([{ id: 'c1', count: 1 }], {
    files: {
      'helpers.py': {
        generated_by: {
          agent: 'claude-code',
          model: 'm',
          at: '2026-09-27T10:00:00Z'
        },
        run: 'r1'
      }
    },
    agent_runs: { r1: { state: 'done' } }
  });
  Object.assign(model.context, { localPath: model.context.path });
  model._contentsManager = {
    get: async (path: string) => {
      if (!disk.has(path)) {
        throw new Error('404: not found');
      }
      return { content: disk.get(path) };
    },
    save: async (path: string, options: { content: string }) => {
      disk.set(path, options.content);
      return {};
    },
    delete: async (path: string) => void disk.delete(path)
  };
  // As the server writes: the module beside the notebook, and the text it held.
  const agentFile = jest.fn(async (body: Record<string, unknown>) => {
    if (refusal) {
      throw refusal;
    }
    const name = String(body.name);
    const held = disk.get(name) ?? null;
    disk.set(name, String(body.content));
    return { status: 'ok', previous: held };
  });
  model.api = { agentStop: async () => undefined, agentFile };
  const run = agentRun(previous);
  model.agentRuns = [run];
  const notices: any[] = [];
  jest
    .spyOn(Notification, 'emit')
    .mockImplementation((_text: unknown, _type: unknown, options: any) => {
      notices.push(options);
      return 'notice';
    });
  jest.spyOn(Notification, 'dismiss').mockImplementation(() => undefined);
  return { model, run, disk, agentFile, notices };
}

let warn: jest.SpyInstance;

beforeEach(() => {
  warn = jest.spyOn(console, 'warn').mockImplementation(() => undefined);
});

afterEach(() => jest.restoreAllMocks());

describe('Remove of a run that rewrote a module', () => {
  it('writes the earlier text back through the route', async () => {
    const { model, run, agentFile } = withRun(EARLIER_TEXT, null);
    await model.discardAgent(run);
    await settle();
    expect(agentFile.mock.calls.map(([body]) => body)).toEqual([
      {
        notebook: 'n.ipynb',
        name: 'helpers.py',
        content: EARLIER_TEXT,
        replace: true
      }
    ]);
  });

  it('leaves the module as it is at an answer 409', async () => {
    const { model, run, disk } = withRun(EARLIER_TEXT, answered(409, LINK));
    await model.discardAgent(run);
    await settle();
    expect(disk.get('helpers.py')).toBe(RUN_TEXT);
  });

  it('warns of an answer 409 as of any module that it could not put back', async () => {
    const { model, run } = withRun(EARLIER_TEXT, answered(409, LINK));
    await model.discardAgent(run);
    await settle();
    expect(warn).toHaveBeenCalledWith(
      'Could not remove helpers.py',
      new Error(LINK)
    );
  });

  it('writes the earlier text back through the contents API at an answer 404', async () => {
    const { model, run, disk } = withRun(
      EARLIER_TEXT,
      answered(404, 'Not Found')
    );
    await model.discardAgent(run);
    await settle();
    expect(disk.get('helpers.py')).toBe(EARLIER_TEXT);
  });
});

describe('Undo of the removal of a run that made a module', () => {
  it('writes the module back through the route', async () => {
    const { model, run, agentFile, notices } = withRun(null, null);
    await model.discardAgent(run);
    await settle();
    notices[0].actions[0].callback();
    await settle();
    expect(agentFile.mock.calls.map(([body]) => body)).toEqual([
      {
        notebook: 'n.ipynb',
        name: 'helpers.py',
        content: RUN_TEXT,
        replace: true
      }
    ]);
  });
});

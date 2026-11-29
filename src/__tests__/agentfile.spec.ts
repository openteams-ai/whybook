/**
 * The module that an agent writes beside the notebook (src/model/epimodel.ts,
 * _agentFile). Jupyter's contents API follows a link, so the view asks the
 * server's route `whybook/internal/agent/file`, which refuses a link on the path. A
 * server without the route, or one that cannot write this way, gets the
 * module through the contents API. No kernel runs.
 */
import './fakes/quiet';

import { RequestError } from '../request';
import { startAgentRun } from './fakes/agent-fake';
import { benchModel } from './fakes/bench-fake';

const CELLS = [
  { id: 'a', source: 'import pandas as pd', count: 1 },
  { id: 'b', source: 'visits = pd.read_csv("visits.csv")', count: 2 }
];

const MODULE = 'def mean(values):\n    return sum(values) / len(values)\n';

/** The route's error answer, as requestAPI throws it. */
function answered(status: number, message: string): RequestError {
  return new RequestError(
    new Response(JSON.stringify({ message }), { status }),
    message,
    { message }
  );
}

/** The server's files, with none written yet. */
function contents() {
  return {
    get: jest.fn(async (path: string) => {
      throw new Error(`no file ${path}`);
    }),
    save: jest.fn(async (path: string) => ({ path }))
  };
}

/** A run about cell [2] of study/pain.ipynb, with the route answered by `agentFile`. */
async function started(agentFile: jest.Mock) {
  const { model } = benchModel(CELLS);
  const files = contents();
  (model as any)._contentsManager = files;
  const fake = await startAgentRun(model, 'b');
  (model as any).api.agentFile = agentFile;
  return { model, files, ...fake };
}

describe("an agent's module, written by the server's route", () => {
  it.each([409, 400])(
    'is refused with the message of an answer %i',
    async status => {
      const message = 'a part of the path is a link: helpers.py';
      const { model, files, tool } = await started(
        jest.fn(async () => {
          throw answered(status, message);
        })
      );
      expect(
        await tool('c1', 'write_file', { path: 'helpers.py', content: MODULE })
      ).toEqual({ status: 'refused', path: 'helpers.py', reason: message });
      expect(files.save).not.toHaveBeenCalled();
      model.dispose();
    }
  );

  it('keeps the text that the file held before, from the answer', async () => {
    const { model, tool, run } = await started(
      jest.fn(async () => ({ status: 'ok', previous: 'OLD = 1\n' }))
    );
    await tool('c1', 'write_file', { path: 'helpers.py', content: MODULE });
    expect(run.steps[0].file?.previous).toBe('OLD = 1\n');
    model.dispose();
  });

  it('asks to replace only a module that the agent wrote before', async () => {
    const agentFile = jest.fn(async (_body: Record<string, unknown>) => ({
      status: 'ok',
      previous: null
    }));
    const { model, tool } = await started(agentFile);
    await tool('c1', 'write_file', { path: 'helpers.py', content: MODULE });
    await tool('c2', 'write_file', { path: 'helpers.py', content: MODULE });
    expect(agentFile.mock.calls.map(([body]) => body)).toEqual([
      {
        notebook: 'study/pain.ipynb',
        name: 'helpers.py',
        content: expect.stringContaining(MODULE),
        replace: false
      },
      {
        notebook: 'study/pain.ipynb',
        name: 'helpers.py',
        content: expect.stringContaining(MODULE),
        replace: true
      }
    ]);
    model.dispose();
  });

  it.each([404, 501])(
    'is saved through the contents API at an answer %i',
    async status => {
      const { model, files, tool } = await started(
        jest.fn(async () => {
          throw answered(status, 'the server cannot write a module this way');
        })
      );
      expect(
        await tool('c1', 'write_file', { path: 'helpers.py', content: MODULE })
      ).toMatchObject({ status: 'ok', path: 'helpers.py' });
      expect(files.save).toHaveBeenCalledWith('study/helpers.py', {
        type: 'file',
        format: 'text',
        content: expect.stringContaining(MODULE)
      });
      model.dispose();
    }
  );
});

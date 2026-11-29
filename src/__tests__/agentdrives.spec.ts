/**
 * The notebook that the server's route for an agent's module reads its
 * folder from (src/model/epimodel.ts, _writeAgentFile). The route names a
 * notebook as the server's files do. On jupyter-collaboration's drive RTC,
 * whose files are the server's own, the notebook's path holds the drive's
 * name before a colon, which the route gets without. The files of any other
 * drive are not the server's, and the module goes through the contents API.
 * No kernel runs.
 */
import './fakes/quiet';

import { startAgentRun } from './fakes/agent-fake';
import { benchModel } from './fakes/bench-fake';

const CELLS = [
  { id: 'a', source: 'import pandas as pd', count: 1 },
  { id: 'b', source: 'visits = pd.read_csv("visits.csv")', count: 2 }
];

const MODULE = 'def mean(values):\n    return sum(values) / len(values)\n';

/**
 * A run about cell [2] of a notebook whose path is `path`, and `localPath`
 * without its drive, with the route and the contents API: no file written.
 */
async function started(path: string, localPath: string) {
  const { model, context } = benchModel(CELLS, { path });
  Object.assign(context, { localPath });
  const files = {
    get: jest.fn(async (file: string) => {
      throw new Error(`no file ${file}`);
    }),
    save: jest.fn(async (file: string) => ({ path: file }))
  };
  (model as any)._contentsManager = files;
  const fake = await startAgentRun(model, 'b');
  const agentFile = jest.fn(async (_body: Record<string, unknown>) => ({
    status: 'ok',
    previous: null
  }));
  (model as any).api.agentFile = agentFile;
  const wrote = async () => {
    await fake.tool('c1', 'write_file', {
      path: 'helpers.py',
      content: MODULE
    });
    return {
      route: agentFile.mock.calls.map(([body]) => body.notebook),
      contents: files.save.mock.calls.map(([file]) => file)
    };
  };
  return { model, wrote };
}

describe("an agent's module beside a notebook of JupyterLab's own drive", () => {
  it("is written by the route, for the notebook's path", async () => {
    const { model, wrote } = await started(
      'study/pain.ipynb',
      'study/pain.ipynb'
    );
    expect(await wrote()).toEqual({
      route: ['study/pain.ipynb'],
      contents: []
    });
    model.dispose();
  });
});

describe("an agent's module beside a notebook of the drive RTC", () => {
  it("is written by the route, for the notebook's path without the drive", async () => {
    const { model, wrote } = await started(
      'RTC:study/pain.ipynb',
      'study/pain.ipynb'
    );
    expect(await wrote()).toEqual({
      route: ['study/pain.ipynb'],
      contents: []
    });
    model.dispose();
  });
});

describe("an agent's module beside a notebook of another drive", () => {
  it('is written through the contents API alone', async () => {
    const { model, wrote } = await started(
      'S3:study/pain.ipynb',
      'study/pain.ipynb'
    );
    expect(await wrote()).toEqual({
      route: [],
      contents: ['S3:study/helpers.py']
    });
    model.dispose();
  });
});

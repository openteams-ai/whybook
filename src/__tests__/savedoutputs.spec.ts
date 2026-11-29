/**
 * The saved outputs of a cell that the view runs (src/model/jobs.ts). A
 * notebook from someone else can keep a script in an output. The outputs go
 * before the cell is trusted, as JupyterLab's CodeCell.execute clears them,
 * so the saved script is never drawn as trusted. No kernel starts.
 */
import './fakes/quiet';

import type { ICodeCellModel } from '@jupyterlab/cells';
import type * as nbformat from '@jupyterlab/nbformat';
import type { IRenderMimeRegistry } from '@jupyterlab/rendermime';
import type { ReadonlyPartialJSONObject } from '@lumino/coreutils';
import { Signal } from '@lumino/signaling';

import { JobManager } from '../model/jobs';
import { fakeNotebook } from './fakes/model-fake';

const SAVED_SCRIPT: nbformat.IDisplayData = {
  output_type: 'display_data',
  data: { 'application/javascript': 'window.__savedScriptRan = true;' },
  metadata: {}
};

/** A Python kernel without subshells that runs a cell with no output. */
function quietKernel() {
  return {
    status: 'idle',
    supportsSubshells: false,
    info: Promise.resolve({ language_info: { name: 'python' } }),
    requestExecute() {
      const future: any = {
        msg: { header: { msg_id: 'run-1' } },
        onIOPub: () => undefined,
        onReply: () => undefined,
        onStdin: () => undefined,
        dispose: () => undefined
      };
      future.done = new Promise(resolve =>
        setTimeout(
          () => resolve({ content: { status: 'ok', execution_count: 1 } }),
          0
        )
      );
      return future;
    }
  };
}

describe('a cell with a saved script in its outputs', () => {
  let cell: ICodeCellModel;
  let jobs: JobManager;
  // How the output area asked to draw the saved script: "any" is trusted.
  let drawnAs: string[];

  beforeEach(() => {
    const nb = fakeNotebook([{ id: 'hello', source: 'print("hello")' }]);
    cell = nb.cells.get(0) as ICodeCellModel;
    cell.outputs.add(SAVED_SCRIPT);
    drawnAs = [];
    jobs = new JobManager({
      sessionContext: {
        session: { kernel: quietKernel() },
        kernelChanged: new Signal({}),
        statusChanged: new Signal({})
      } as any,
      rendermime: {
        preferredMimeType: (
          bundle: ReadonlyPartialJSONObject,
          safe: 'ensure' | 'prefer' | 'any'
        ) => {
          if ('application/javascript' in bundle) {
            drawnAs.push(safe);
          }
          return undefined;
        }
      } as unknown as IRenderMimeRegistry
    });
  });

  afterEach(() => {
    jobs.dispose();
  });

  it('has no output when the run trusts it', async () => {
    const outputsWhenTrusted: number[] = [];
    cell.stateChanged.connect((_, change) => {
      if (change.name === 'trusted' && change.newValue) {
        outputsWhenTrusted.push(cell.outputs.length);
      }
    });
    await jobs.run(cell, {
      label: '[ ]',
      text: 'print("hello")',
      subshell: false
    });
    expect(cell.trusted).toBe(true);
    expect(outputsWhenTrusted).toEqual([0]);
  });

  it('never draws the saved script as trusted', async () => {
    await jobs.run(cell, {
      label: '[ ]',
      text: 'print("hello")',
      subshell: false
    });
    expect(drawnAs).not.toContain('any');
  });
});

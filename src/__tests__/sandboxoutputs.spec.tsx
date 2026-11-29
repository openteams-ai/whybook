/**
 * The outputs of what Whybook runs in a sandboxed kernel (design iteration
 * 1.149). The sandbox bounds the kernel's process, and a script of an output
 * runs in the page. With the setting untrustedSandboxOutputs on, a cell and a
 * preview that a sandboxed kernel runs keep their outputs untrusted, and
 * JupyterLab draws them without their scripts. No kernel starts.
 */
import './fakes/quiet';

import type { ICodeCellModel } from '@jupyterlab/cells';
import type * as nbformat from '@jupyterlab/nbformat';
import type { IRenderMimeRegistry } from '@jupyterlab/rendermime';
import type { ReadonlyPartialJSONObject } from '@lumino/coreutils';
import * as React from 'react';

import type { EpiModel } from '../model/epimodel';
import { RightPanel } from '../ui/exploration';
import { benchModel } from './fakes/bench-fake';
import { mount, settle } from './fakes/bench-render';

const IPYKERNEL = [
  'python',
  '-m',
  'ipykernel_launcher',
  '-f',
  '{connection_file}'
];

/** The server's kernels: Python, and Python in Whybook's sandbox. */
const KERNELSPECS = {
  python3: {
    name: 'python3',
    display_name: 'Python 3 (ipykernel)',
    language: 'python',
    argv: IPYKERNEL
  },
  'python3-sandboxed': {
    name: 'python3-sandboxed',
    display_name: 'Python 3 (sandboxed)',
    language: 'python',
    argv: IPYKERNEL,
    metadata: { kernel_provisioner: { provisioner_name: 'whybook-sandbox' } }
  }
};

/** An output whose script runs in the page when it is drawn as trusted. */
const SCRIPT: nbformat.IDisplayData = {
  output_type: 'display_data',
  data: { 'text/html': '<script>fetch("/api/contents/notes.txt")</script>' },
  metadata: {}
};

/** A question whose code shows in the sidebar, as a preview. */
const QUICK_LOOK = {
  id: 'quick',
  text: 'Show the report',
  type: 'descriptive',
  origin: 'template',
  probability: null,
  reasons: [],
  placement: null,
  code: 'display(HTML(report))'
};

/** A kernel named `name`, without subshells, that runs a cell with no output. */
function quietKernel(name: string) {
  return {
    name,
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

/**
 * A view of a notebook whose kernel is `kernel`, with untrustedSandboxOutputs
 * as the analyst chose it. The registry keeps how each HTML output was asked
 * for: "any" draws it as trusted, "ensure" without its scripts.
 */
function viewOf(kernel: string, untrusted: boolean) {
  const drawnAs: string[] = [];
  const rendermime = {
    preferredMimeType: (
      bundle: ReadonlyPartialJSONObject,
      safe: 'ensure' | 'prefer' | 'any'
    ) => {
      if ('text/html' in bundle) {
        drawnAs.push(safe);
      }
      return undefined;
    }
  } as unknown as IRenderMimeRegistry;
  const { nb, model } = benchModel(
    [{ id: 'report', source: 'display(HTML(report))' }],
    { rendermime }
  );
  Object.assign(model.sessionContext, {
    session: { kernel: quietKernel(kernel) },
    specsManager: { specs: { default: 'python3', kernelspecs: KERNELSPECS } }
  });
  Object.assign(model.settings, { untrustedSandboxOutputs: untrusted });
  // The plot hooks wait for a kernel that answers.
  jest.spyOn(model.plotHooks, 'ready').mockResolvedValue(null);
  const cell = nb.cells.get(0) as ICodeCellModel;
  return { model, cell, drawnAs };
}

async function run(model: EpiModel, cell: ICodeCellModel): Promise<void> {
  await model.jobs.run(cell, {
    label: '[ ]',
    text: cell.sharedModel.getSource(),
    subshell: false
  });
}

describe('a cell that Whybook runs in a sandboxed kernel', () => {
  it('is not trusted after it runs, with untrustedSandboxOutputs on', async () => {
    const { model, cell } = viewOf('python3-sandboxed', true);
    // As a run in a kernel outside the sandbox left it.
    cell.trusted = true;
    await run(model, cell);
    expect(cell.trusted).toBe(false);
    model.dispose();
  });

  it('is trusted after it runs, with untrustedSandboxOutputs off', async () => {
    const { model, cell } = viewOf('python3-sandboxed', false);
    await run(model, cell);
    expect(cell.trusted).toBe(true);
    model.dispose();
  });
});

describe('a cell that Whybook runs in a kernel outside the sandbox', () => {
  it('is trusted after it runs, with untrustedSandboxOutputs on', async () => {
    const { model, cell } = viewOf('python3', true);
    await run(model, cell);
    expect(cell.trusted).toBe(true);
    model.dispose();
  });
});

describe('a preview that a sandboxed kernel runs', () => {
  it('draws its outputs untrusted, with untrustedSandboxOutputs on', async () => {
    const { model, drawnAs } = viewOf('python3-sandboxed', true);
    (model.bridge as any).execute = async () => ({
      outputs: [SCRIPT],
      error: null
    });
    await (model as any)._preview(QUICK_LOOK, null);
    const view = await mount(<RightPanel model={model} width={300} />);
    await settle();
    expect(new Set(drawnAs)).toEqual(new Set(['ensure']));
    await view.unmount();
    model.dispose();
  });
});

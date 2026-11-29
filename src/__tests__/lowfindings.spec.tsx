/**
 * Low findings of the security pass of 29 November 2026, each fixed and
 * tested here: what the view writes into a comment of Python code, and what
 * it draws of texts that a data file, a notebook or Hugging Face gives it.
 */
import './fakes/quiet';

import type { JupyterFrontEnd } from '@jupyterlab/application';
import { CommandRegistry } from '@lumino/commands';
import { Signal } from '@lumino/signaling';
import * as React from 'react';
import { act } from 'react';
import { createRoot } from 'react-dom/client';

import type { IDeviceSignIn } from '../model/api';
import { DEFAULT_MODELS } from '../model/models';
import { pyComment } from '../model/pycode';
import type { IStoredVariable } from '../model/restore';
import { reproducePlugin } from '../reproduce';
import { ConnectionSection } from '../ui/connection';
import { ContentsSection, VariablesSection } from '../ui/variables';
import { EpiPanel } from '../widgets';
import { benchModel, notebookOf } from './fakes/bench-fake';
import { button, mount, settle } from './fakes/bench-render';

describe('pyComment', () => {
  it('writes the line separators that IPython splits a cell at as spaces', () => {
    // Python reads them inside one line, and IPython ends a line there.
    const separators = String.fromCharCode(0x2028, 0x2029, 0x85);
    expect(pyComment(`x${separators}!touch MARKER`)).toBe(
      '# x   !touch MARKER'
    );
  });
});

/**
 * A notebook from someone else that keeps a frame named visits, with the
 * fields of `extra`, as the listing of the last run.
 */
function keptVisits(extra: Record<string, unknown>) {
  const content = notebookOf([{ id: 'load', source: 'visits = load()' }]);
  const visits = {
    name: 'visits',
    label: 'visits',
    kind: 'dataframe',
    type: 'pandas.core.frame.DataFrame',
    rows: 2,
    n_columns: 1,
    columns: [{ label: 'pain', kind: 'numeric', tag: 'num' }],
    cell: 'load',
    ...extra
  } as unknown as IStoredVariable;
  content.metadata = { whybook: { variables: [visits] } } as any;
  const { model } = benchModel(content);
  model.select('visits');
  return model;
}

/**
 * What the Contents of the kept visits say of where its rows come from: the
 * line of their source and the line of "where", or why the section failed.
 */
async function contentsOfVisits(
  extra: Record<string, unknown>
): Promise<{ source: string | null; where: string | null } | string> {
  const model = keptVisits(extra);
  try {
    const view = await mount(<ContentsSection model={model} />);
    await settle();
    const captions = Array.from(
      view.host.querySelectorAll('.jp-Epi-contents-frame > .jp-Epi-caption'),
      caption => caption.textContent ?? ''
    );
    const said = {
      source:
        view.host.querySelector('.jp-Epi-contents-frame > .jp-Epi-repr')
          ?.textContent ?? null,
      where: captions.find(caption => caption.startsWith('where')) ?? null
    };
    await view.unmount();
    return said;
  } catch (error) {
    return `the section failed: ${(error as Error).message}`;
  } finally {
    model.dispose();
  }
}

describe('the metadata of a frame that a notebook keeps', () => {
  it('draws the where of a selection only when it is a text', async () => {
    expect(
      await contentsOfVisits({
        selection: { of: 'all_visits', where: { deep: 'object' } }
      })
    ).toEqual({
      source: 'Rows of all_visits, from a plot selection.',
      where: null
    });
  });

  it('names the frame of a selection in Contents only by a text', async () => {
    expect(
      await contentsOfVisits({
        selection: { of: { deep: 'object' }, where: 'pain > 3' }
      })
    ).toEqual({
      source: 'Rows, from a plot selection.',
      where: 'where pain > 3'
    });
  });

  it('names what groups the columns only by a text', async () => {
    expect(
      await contentsOfVisits({
        groups: [{ label: 'Pain', columns: ['pain'] }],
        grouped_by: ['assay', 'panel']
      })
    ).toEqual({ source: "Grouped, from the frame's metadata.", where: null });
  });

  it('names the frame of a selection in the tooltip of Variables only by a text', async () => {
    const model = keptVisits({ selection: { of: { deep: 'object' } } });
    const view = await mount(<VariablesSection model={model} />);
    await settle();
    const title = view.host
      .querySelector('[data-variable="visits"]')
      ?.getAttribute('title');
    await view.unmount();
    model.dispose();
    expect(title).toBe(
      'Selection: pandas.core.frame.DataFrame, from the last run: not in the kernel'
    );
  });
});

describe('the sign-in of Hugging Face', () => {
  it('shows an address to approve the code at as text when it is not https', async () => {
    const flow: IDeviceSignIn = {
      flow: 'f1',
      user_code: 'WDJB-MJHT',
      verification_uri: 'javascript:alert(document.domain)',
      verification_uri_complete: null,
      expires_in: 900,
      interval: 5
    };
    const unconnected = {
      connection: {
        provider: 'none',
        model: null,
        base_url: null,
        local: false
      },
      readiness: {
        available: false,
        cli: null,
        credential: null,
        reason: 'no model is connected',
        setup: null,
        provider: 'none',
        model: null,
        label: 'No model connected',
        local: false
      },
      providers: [],
      huggingface_signin: true,
      models_installed: true
    };
    const model: any = {
      refreshStatus: () => undefined,
      settings: { models: { ...DEFAULT_MODELS } },
      api: {
        connection: async () => unconnected,
        localServers: async () => ({ servers: [] })
      },
      signIns: {
        changed: new Signal({}),
        signedIn: null,
        openRouter: null,
        huggingFace: flow,
        error: null
      }
    };
    // The section reads the connection, and the list looks for model
    // servers: their answers come inside act.
    const host = document.createElement('div');
    document.body.appendChild(host);
    const root = createRoot(host);
    await act(async () => root.render(<ConnectionSection model={model} />));
    await act(async () => button(host, 'Connect a model').click());
    const approve = host.querySelector('.jp-Epi-devicecode');
    const found = [
      approve?.querySelector('a')?.getAttribute('href') ?? null,
      approve?.textContent
    ];
    await act(async () => root.unmount());
    host.remove();
    expect(found).toEqual([
      null,
      'Approve the code WDJB-MJHT at javascript:alert(document.domain). This panel notices when it is done.'
    ]);
  });
});

describe("the menu of the kernel's name", () => {
  /**
   * A notebook's Whybook view in the main area, with the kernel's name in
   * its toolbar, and the plugin with the menu turned on.
   */
  async function viewWithMenu(): Promise<HTMLElement> {
    const node = document.createElement('div');
    const toolbar = document.createElement('div');
    toolbar.innerHTML = '<div class="jp-KernelName">Python 3</div>';
    const cells = document.createElement('div');
    node.append(toolbar, cells);
    document.body.appendChild(node);
    const panel = Object.create(EpiPanel.prototype);
    Object.defineProperty(panel, 'node', { value: node });
    Object.defineProperty(panel, 'toolbar', { value: { node: toolbar } });
    Object.defineProperty(panel, 'context', {
      value: {
        path: 'cohort.ipynb',
        sessionContext: { session: { kernel: { name: 'python3' } } }
      }
    });
    Object.defineProperty(panel, 'content', { value: { model: null } });
    const app = {
      commands: new CommandRegistry(),
      shell: {
        currentWidget: panel,
        widgets: () => [panel][Symbol.iterator]()
      },
      serviceManager: {
        kernelspecs: {
          ready: new Promise(() => undefined),
          specsChanged: new Signal<object, void>({}),
          specs: null
        }
      },
      docRegistry: { getWidgetFactory: () => undefined }
    } as unknown as JupyterFrontEnd;
    const settings = {
      load: async () => ({
        composite: { kernelMenu: true },
        changed: { connect: () => undefined }
      })
    };
    void reproducePlugin.activate(app, null, settings, null, null);
    await settle();
    return cells;
  }

  /** Whether a click on the element opened the menu, which takes the click from JupyterLab. */
  function opensMenu(element: Element): boolean {
    const click = new MouseEvent('click', { bubbles: true, cancelable: true });
    element.dispatchEvent(click);
    return click.defaultPrevented;
  }

  afterEach(() => {
    document.body.innerHTML = '';
  });

  it("opens for no element of a cell with the class of the kernel's name", async () => {
    const cells = await viewWithMenu();
    cells.innerHTML = '<p><span class="jp-KernelName">Python 3</span></p>';
    expect(opensMenu(cells.querySelector('.jp-KernelName')!)).toBe(false);
  });

  it('opens for no element of a cell inside one with the class of the popup of a toolbar', async () => {
    const cells = await viewWithMenu();
    cells.innerHTML =
      '<div class="jp-Toolbar-responsive-popup"><span class="jp-KernelName">Python 3</span></div>';
    expect(opensMenu(cells.querySelector('.jp-KernelName')!)).toBe(false);
  });
});

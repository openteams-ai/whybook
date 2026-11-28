/**
 * Whybook's status in the menu bar of Jupyter Notebook 7, which has no
 * status bar: icons and numbers, with the words in their tooltips, while
 * Whybook is in the main area.
 */
import './fakes/quiet';

import type { JupyterFrontEnd } from '@jupyterlab/application';
import { Signal } from '@lumino/signaling';
import { Widget } from '@lumino/widgets';
import { act } from 'react';

import type { EpiModel } from '../model/epimodel';
import { DEFAULT_MODELS } from '../model/models';
import type { AgentRuns } from '../model/runs';
import { MenuStatus } from '../ui/menustatus';
import { CurrentModel } from '../widgets';

(globalThis as any).IS_REACT_ACT_ENVIRONMENT = true;

/** A view model with the parts that the status reads. */
function fakeModel(
  jobs: Record<string, unknown> = {},
  ready = true
): EpiModel & { requestModelsPanel: jest.Mock } {
  return {
    changed: new Signal<object, void>({}),
    jobs: {
      busy: 2,
      capacity: 8,
      parallel: true,
      queued: 0,
      longest: null,
      serialReason: null,
      ...jobs
    },
    unsupported: () => true,
    aiOff: () =>
      ready
        ? null
        : { reason: 'no AI model is set up on the server', setup: null },
    policyStatus: null,
    settings: { models: DEFAULT_MODELS },
    requestModelsPanel: jest.fn()
  } as never;
}

/** The agents' runs, with this many that go on. */
function fakeRuns(going: number): AgentRuns {
  return {
    changed: new Signal<object, void>({}),
    going: () => Array.from({ length: going }, () => ({}))
  } as never;
}

/** The status in the menu bar of a page whose main area shows `shown`. */
async function menuStatus(
  model: EpiModel,
  options: { runs?: AgentRuns; whybook?: boolean } = {}
) {
  const whybook = new Widget();
  const editor = new Widget();
  const currentChanged = new Signal<object, unknown>({});
  const shell = {
    currentWidget: options.whybook === false ? editor : whybook,
    currentChanged
  } as unknown as JupyterFrontEnd.IShell;
  const current = new CurrentModel();
  current.model = model;
  const explored: number[] = [];
  const status = new MenuStatus({
    shell,
    current,
    runs: options.runs ?? null,
    isWhybook: widget => widget === whybook,
    onExplore: () => void explored.push(1)
  });
  await act(async () => {
    Widget.attach(status, document.body);
  });
  const item = (name: string) =>
    status.node.querySelector(
      `.jp-Epi-menustatus-${name}`
    ) as HTMLElement | null;
  return { status, item, shell, currentChanged, whybook, editor, explored };
}

afterEach(() => {
  document.body.innerHTML = '';
});

describe("Whybook's status in the menu bar of Notebook 7", () => {
  it('counts the parallel runs busy out of those that can run, with the words in the tooltip', async () => {
    const { item } = await menuStatus(fakeModel({ busy: 2, queued: 3 }));
    expect(item('parallel')!.textContent).toBe('2/8 +3');
    expect(item('parallel')!.title).toMatch(
      /^2 of 8 parallel runs busy, 3 queued\./
    );
  });

  it('says that branches run one after another when the kernel has no subshells', async () => {
    const { item } = await menuStatus(fakeModel({ parallel: false }));
    expect(item('parallel')!.textContent).toBe('off');
    expect(item('parallel')!.title).toMatch(/^This kernel has no subshells/);
  });

  it('shows a green dot while a model answers, and opens the AI models panel on a click', async () => {
    const model = fakeModel();
    const { item } = await menuStatus(model);
    const ai = item('ai')!;
    expect(ai.classList.contains('jp-mod-ready')).toBe(true);
    await act(async () => {
      ai.click();
    });
    expect(model.requestModelsPanel).toHaveBeenCalled();
  });

  it('gives the reason in the tooltip of the AI models while no model answers', async () => {
    const { item } = await menuStatus(fakeModel({}, false));
    expect(item('ai')!.classList.contains('jp-mod-ready')).toBe(false);
    expect(item('ai')!.title).toContain('no AI model is set up on the server');
  });

  it("counts the agents' runs that go on, and leads to the Exploration panel", async () => {
    const { item, explored } = await menuStatus(fakeModel(), {
      runs: fakeRuns(2)
    });
    expect(item('agents')!.textContent).toBe('2');
    await act(async () => {
      item('agents')!.click();
    });
    expect(explored).toEqual([1]);
  });

  it("shows no count of agents' runs while none goes on", async () => {
    const { item } = await menuStatus(fakeModel(), { runs: fakeRuns(0) });
    expect(item('agents')).toBeNull();
  });

  it('shows while Whybook is in the main area, and hides with the notebook editor', async () => {
    const { status, shell, currentChanged, editor, whybook } = await menuStatus(
      fakeModel(),
      { whybook: false }
    );
    expect(status.isHidden).toBe(true);
    (shell as { currentWidget: Widget }).currentWidget = whybook;
    currentChanged.emit({ newValue: whybook });
    expect(status.isHidden).toBe(false);
    (shell as { currentWidget: Widget }).currentWidget = editor;
    currentChanged.emit({ newValue: editor });
    expect(status.isHidden).toBe(true);
  });
});

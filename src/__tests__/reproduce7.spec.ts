/**
 * The notebook that an agent's run makes, as the Check-up's question "Would I
 * get the same results in R?" does, on a notebook's page of Jupyter Notebook
 * 7. The page shows one notebook, and Notebook opens any other in a new
 * browser tab and closes it on this page, unless the call says `_noref`
 * (@jupyter-notebook/docmanager-extension). The fake opener does the same.
 */
import './fakes/quiet';

import type { JupyterFrontEnd } from '@jupyterlab/application';
import { PageConfig } from '@jupyterlab/coreutils';
import { CommandRegistry } from '@lumino/commands';
import { Signal } from '@lumino/signaling';

import type { INotebookHost } from '../model/runs';
import { reproducePlugin } from '../reproduce';
import { EpiPanel } from '../widgets';

/** A Whybook view of a notebook, with the parts that the host reads. */
function fakeView(path: string) {
  const disposed = new Signal<object, void>({});
  const view = {
    id: `view-${path}`,
    isDisposed: false,
    disposed,
    dispose() {
      if (!view.isDisposed) {
        view.isDisposed = true;
        disposed.emit();
      }
    },
    saves: 0,
    context: {
      path,
      ready: Promise.resolve(),
      model: { dirty: true },
      save: async () => {
        view.saves++;
        view.context.model.dirty = false;
      },
      sessionContext: {
        ready: Promise.resolve(),
        session: { kernel: { info: Promise.resolve({}) } }
      }
    },
    content: { model: { path, showCell: jest.fn() } }
  };
  return view;
}

type FakeView = ReturnType<typeof fakeView>;

/** The Whybook view of the page's own notebook, in the main area. */
function shownView(path: string): EpiPanel & FakeView {
  const view = Object.create(EpiPanel.prototype);
  const fake = fakeView(path);
  Object.defineProperty(view, 'context', { value: fake.context });
  Object.defineProperty(view, 'content', { value: fake.content });
  Object.defineProperty(view, 'id', { value: fake.id });
  return view;
}

/** The host of a page: Notebook 7's notebook page, or JupyterLab's. */
function hostOn(page: 'notebooks' | '') {
  PageConfig.setOption('notebookPage', page);
  const opened: Record<string, unknown>[] = [];
  const views: FakeView[] = [];
  /** The notebooks that Notebook opened in a new browser tab. */
  const tabs: string[] = [];
  const commands = new CommandRegistry();
  commands.addCommand('docmanager:new-untitled', {
    execute: () => ({ path: 'Untitled.ipynb' })
  });
  commands.addCommand('docmanager:open', {
    execute: args => {
      opened.push(args);
      const view = fakeView(args.path as string);
      views.push(view);
      const ref = (args.options as { ref?: string } | undefined)?.ref;
      if (page && ref !== '_noref') {
        tabs.push(args.path as string);
        view.dispose();
      }
      return view as never;
    }
  });
  const main = shownView('cohort.ipynb');
  const shell = {
    currentWidget: main,
    widgets: () => [main][Symbol.iterator](),
    activateById: () => undefined
  };
  const stopped: string[] = [];
  const deleted: string[] = [];
  const serviceManager = {
    contents: {
      rename: async () => undefined,
      delete: async (path: string) => void deleted.push(path)
    },
    sessions: { stopIfNeeded: async (path: string) => void stopped.push(path) },
    kernelspecs: {
      ready: new Promise(() => undefined),
      specsChanged: new Signal<object, void>({}),
      specs: null
    },
    serverSettings: { baseUrl: 'http://localhost:8936/' }
  };
  const app = {
    commands,
    shell,
    serviceManager,
    docRegistry: { getWidgetFactory: () => undefined }
  } as unknown as JupyterFrontEnd;
  const runs = { host: null as INotebookHost | null };
  void reproducePlugin.activate(app, runs, null, null, null);
  return { host: runs.host!, opened, views, tabs, main, stopped, deleted };
}

const MADE = { path: 'visits.R.ipynb', kernel: 'xr', beside: 'cohort.ipynb' };

afterEach(() => {
  PageConfig.setOption('notebookPage', '');
  jest.restoreAllMocks();
});

describe("The notebook that a run makes, on a notebook's page of Notebook 7", () => {
  it('stays open on the page, off it, with the kernel asked for', async () => {
    const { host, opened, tabs } = hostOn('notebooks');
    const model = await host.create(MADE);
    expect(tabs).toEqual([]);
    expect(opened).toEqual([
      {
        path: 'visits.R.ipynb',
        factory: 'Whybook',
        kernel: { name: 'xr' },
        options: { ref: '_noref' }
      }
    ]);
    expect(host.modelOf('visits.R.ipynb')).toBe(model);
  });

  it('opens on its own page in a new tab, at the cell, once this page has saved it', async () => {
    const { host, views } = hostOn('notebooks');
    await host.create(MADE);
    const tab = { location: { href: '' } };
    const open = jest
      .spyOn(window, 'open')
      .mockReturnValue(tab as unknown as Window);
    await host.show('visits.R.ipynb', 'c-1');
    expect(open).toHaveBeenCalledWith('', '_blank');
    expect(views[0].saves).toBe(1);
    expect(tab.location.href).toBe(
      'http://localhost:8936/notebooks/visits.R.ipynb?factory=Whybook&whybook-cell=c-1'
    );
    expect(views[0].isDisposed).toBe(false);
  });

  it('opens no tab for a view that does not take the focus', async () => {
    const { host, tabs } = hostOn('notebooks');
    await host.create(MADE);
    const open = jest.spyOn(window, 'open');
    await host.show('visits.R.ipynb', null, false);
    expect(open).not.toHaveBeenCalled();
    expect(tabs).toEqual([]);
  });

  it("shows a cell of the page's own notebook in place", async () => {
    const { host, main } = hostOn('notebooks');
    const open = jest.spyOn(window, 'open');
    await host.show('cohort.ipynb', 'c-2');
    expect(open).not.toHaveBeenCalled();
    expect(main.content.model.showCell).toHaveBeenCalledWith('c-2');
  });

  it('goes when the run removes it: closed without saving, its kernel stopped and its file deleted', async () => {
    const { host, views, stopped, deleted } = hostOn('notebooks');
    await host.create(MADE);
    await host.remove('visits.R.ipynb');
    expect(views[0].context.model.dirty).toBe(false);
    expect(views[0].isDisposed).toBe(true);
    expect(stopped).toEqual(['visits.R.ipynb']);
    expect(deleted).toEqual(['visits.R.ipynb']);
    expect(host.modelOf('visits.R.ipynb')).toBeNull();
  });
});

describe('The notebook that a run makes, in JupyterLab', () => {
  it("opens in a tab after the first notebook's, without the focus", async () => {
    const { host, opened, main } = hostOn('');
    await host.create(MADE);
    expect(opened[0].options).toEqual({
      mode: 'tab-after',
      ref: main.id,
      activate: false
    });
  });
});

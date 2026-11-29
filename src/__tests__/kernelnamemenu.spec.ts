/**
 * The menu of the kernel's name (src/reproduce.ts). With the setting Kernel
 * menu on, a click on the kernel's name in the toolbar of a notebook, or of
 * its Whybook view, opens a menu of kernels and Reproduce in another kernel
 * in place of JupyterLab's dialog. A cell's Markdown or output can hold an
 * element with the class of the kernel's name: a click on it opens no menu.
 */
import './fakes/quiet';

import type { JupyterFrontEnd } from '@jupyterlab/application';
import { CommandRegistry } from '@lumino/commands';
import { Signal } from '@lumino/signaling';

import { reproducePlugin } from '../reproduce';
import { EpiPanel } from '../widgets';
import { settle } from './fakes/bench-render';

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

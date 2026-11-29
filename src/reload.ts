import type { JupyterFrontEnd } from '@jupyterlab/application';
import { PageConfig } from '@jupyterlab/coreutils';
import { DocumentWidget } from '@jupyterlab/docregistry';
import type { Widget } from '@lumino/widgets';

/** How long after the layout is restored the page may still open the file of its URL. */
const ROUTE_WAIT = 10000;
/** How long the copy may take to draw its cells before it closes anyway. */
const COPY_WAIT = 30000;

/** What a command execution reports, as the command registry emits it. */
interface IExecuted {
  id: string;
  args: { path?: unknown; factory?: unknown };
  result: Promise<unknown>;
}

/**
 * After each reload, jupyterlab-unfold opens the file of the page's URL,
 * /lab/tree/<path>, in the file's default view, even when the layout has a
 * tab of that file (jupyterlab-contrib/jupyterlab-unfold#70). JupyterLab
 * writes the path of the current document there, a Whybook view's too, so
 * each reload opens the notebook of the current Whybook view a second time,
 * in JupyterLab's notebook view, in front. On JupyterLab 4.6 the URL's route
 * then shows a notebook view of the file again, and 4.7 runs no route for a
 * file that the layout restored.
 *
 * This closes each tab of the file that opens after the restore without the
 * analyst asking for it, and shows the tab that the layout made current
 * again. Drop this when jupyterlab-unfold leaves the file of the URL to
 * JupyterLab and Whybook needs JupyterLab 4.7.
 */
export function closeReloadCopy(
  app: JupyterFrontEnd,
  findView: (path: string) => Widget | undefined,
  treePath: string = PageConfig.getOption('treePath')
): void {
  if (!treePath) {
    return;
  }
  // The layout restorer and the analyst open a tab of the file with a
  // factory, and the URL's route of JupyterLab 4.6 with none.
  let asked = 0;
  const routes: Promise<unknown>[] = [];
  let routed = (result: Promise<unknown>) => void routes.push(result);
  const watch = (_: unknown, executed: IExecuted) => {
    if (executed.id !== 'docmanager:open' || executed.args.path !== treePath) {
      return;
    }
    if (executed.args.factory) {
      asked += 1;
      const done = () => {
        asked -= 1;
      };
      executed.result.then(done, done);
    } else {
      routed(executed.result);
    }
  };
  // The registry's own type of its arguments is looser than this one.
  const signal = app.commands.commandExecuted as unknown as {
    connect: (slot: typeof watch) => void;
    disconnect: (slot: typeof watch) => void;
  };
  signal.connect(watch);
  void app.restored
    .then(() => {
      const view = findView(treePath);
      // The tab that the layout made current, and the tabs that it restored.
      const shown = app.shell.currentWidget;
      const restored = new Set(app.shell.widgets('main'));
      if (!view || !shown) {
        signal.disconnect(watch);
        return;
      }
      const closing = new Set<Widget>();
      const isCopy = (widget: unknown): widget is DocumentWidget =>
        widget instanceof DocumentWidget &&
        widget.context.path === treePath &&
        !restored.has(widget);
      const settle = (widget: unknown) => {
        if (!shown.isDisposed && app.shell.currentWidget !== shown) {
          app.shell.activateById(shown.id);
        }
        if (isCopy(widget) && !closing.has(widget)) {
          closing.add(widget);
          void closeWhenDrawn(widget);
        }
      };
      // jupyterlab-unfold opens the copy with the document manager, with no
      // command, and the shell makes it current.
      const changed = (_: unknown, args: { newValue: Widget | null }) => {
        const widget = args.newValue;
        if (asked === 0 && isCopy(widget)) {
          // The shell is still adding the copy.
          window.setTimeout(() => settle(widget), 0);
        }
      };
      const current = app.shell.currentChanged;
      current?.connect(changed);
      routed = result => void result.then(settle, () => undefined);
      routes.forEach(routed);
      window.setTimeout(() => {
        signal.disconnect(watch);
        current?.disconnect(changed);
      }, ROUTE_WAIT);
    })
    .catch(reason => {
      signal.disconnect(watch);
      console.warn(
        'Could not check the notebook that the reload opened',
        reason
      );
    });
}

/**
 * Close the copy once its cells are drawn: JupyterLab's notebook keeps drawing
 * them while the browser is idle, and throws when it has closed in the
 * meantime.
 */
async function closeWhenDrawn(copy: DocumentWidget): Promise<void> {
  await copy.revealed;
  const started = Date.now();
  const drawn = () =>
    (
      (copy.content as { widgets?: { isPlaceholder(): boolean }[] }).widgets ??
      []
    ).every(cell => !cell.isPlaceholder());
  const close = () => {
    if (copy.isDisposed) {
      return;
    }
    if (drawn() || Date.now() - started > COPY_WAIT) {
      window.setTimeout(() => copy.close(), 500);
    } else {
      window.setTimeout(close, 250);
    }
  };
  close();
}

/**
 * Who else has a notebook open (src/model/presence.ts): the names that
 * jupyter-collaboration puts in the awareness of the notebook's shared
 * model, which pause a ChatGPT plan in that notebook.
 */
import './fakes/quiet';

import { NotebookModel } from '@jupyterlab/notebook';

import type { NotebookAwareness } from '../model/presence';
import { othersIn } from '../model/presence';
import { benchModel } from './fakes/bench-fake';

const ME = { username: 'u-me', display_name: 'Anonymous Ganymede' };
const IO = { username: 'u-io', display_name: 'Anonymous Io' };
const ARIEL = { username: 'u-ariel', display_name: 'Anonymous Ariel' };

/** The awareness of a notebook, with the page's user and these other clients, as jupyter-collaboration's provider fills it. */
function awarenessWith(
  awareness: NotebookAwareness,
  clients: Record<number, Record<string, unknown>>
): NotebookAwareness {
  awareness.setLocalStateField('user', ME);
  const added: number[] = [];
  for (const [client, user] of Object.entries(clients)) {
    awareness.states.set(Number(client), { user });
    added.push(Number(client));
  }
  awareness.emit('change', [{ added, updated: [], removed: [] }, 'remote']);
  return awareness;
}

describe('othersIn', () => {
  it('names each other person once, in order', () => {
    const awareness = awarenessWith(new NotebookModel().sharedModel.awareness, {
      101: IO,
      102: ARIEL,
      103: IO
    });
    expect(othersIn(awareness)).toEqual(['Anonymous Ariel', 'Anonymous Io']);
  });

  it("leaves out the page's own user in another tab", () => {
    const awareness = awarenessWith(new NotebookModel().sharedModel.awareness, {
      101: ME
    });
    expect(othersIn(awareness)).toEqual([]);
  });
});

describe('EpiModel.othersInNotebook', () => {
  it('follows the people who open the notebook', () => {
    const { nb, model } = benchModel([{ id: 'c1', source: 'x = 1' }]);
    const seen: (readonly string[])[] = [];
    model.othersChanged.connect((_, others) => seen.push(others));
    awarenessWith(nb.sharedModel.awareness, { 101: IO });
    expect(seen).toEqual([['Anonymous Io']]);
    model.dispose();
  });
});

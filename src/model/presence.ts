import type { INotebookModel } from '@jupyterlab/notebook';

/** The awareness of a notebook's shared model: jupyter-collaboration fills it with the people who have the notebook open. */
export type NotebookAwareness = INotebookModel['sharedModel']['awareness'];

/** The user that jupyter-collaboration puts in each client's awareness state. */
interface IAwareUser {
  username?: string;
  display_name?: string;
  name?: string;
}

/**
 * The names of the other people who have the notebook open, sorted, each
 * once. The page's own user is left out, also in another tab; without
 * jupyter-collaboration the awareness has no other client, so the list is
 * empty.
 */
export function othersIn(awareness: NotebookAwareness): string[] {
  const own = (awareness.getLocalState()?.user as IAwareUser | undefined)
    ?.username;
  const names = new Map<string, string>();
  awareness.getStates().forEach((state, client) => {
    const user = state?.user as IAwareUser | undefined;
    if (
      client === awareness.clientID ||
      !user?.username ||
      user.username === own
    ) {
      return;
    }
    names.set(user.username, user.display_name || user.name || user.username);
  });
  return [...names.values()].sort();
}

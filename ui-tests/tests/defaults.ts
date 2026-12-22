import type { IJupyterLabPageFixture } from '@jupyterlab/galata';

/** A default that a model picked from a signature, with its reason. */
export interface IPick {
  param: string;
  why: string;
}

export const HOW: IPick = {
  param: 'how',
  why: 'Rows without a match in both frames are dropped.'
};

/**
 * Answer the view's request for the defaults that the server kept, as if a
 * model had read these functions for an earlier notebook: `picks` by the
 * name of the function, such as `DataFrame.merge`. No model is asked.
 */
export async function keptDefaults(
  page: IJupyterLabPageFixture,
  picks: Record<string, IPick[]>
): Promise<void> {
  await page.route(/\/whybook\/defaults(\?|$)/, async route => {
    const { functions } = route.request().postDataJSON();
    await route.fulfill({
      json: {
        answers: functions
          .filter((item: any) => picks[item.name])
          .map((item: any) => ({
            function: item.function,
            library: item.library,
            version: item.version,
            picks: picks[item.name],
            by: {
              choice: 'remote',
              model: 'fake/model',
              at: '2026-10-01T09:00:00Z'
            }
          }))
      }
    });
  });
}

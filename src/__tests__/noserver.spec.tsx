import { PageConfig } from '@jupyterlab/coreutils';
import { ServerConnection } from '@jupyterlab/services';
import * as React from 'react';

import {
  noServerReason,
  noWhybookServer,
  RequestError,
  requestAPI
} from '../request';
import { QuestionsSection } from '../ui/variables';
import type { IBenchCell } from './fakes/bench-fake';
import { benchModel } from './fakes/bench-fake';
import { mount, settle } from './fakes/bench-render';

/** The error page of a static file server, such as one that serves a JupyterLite site. */
const PAGE =
  '<!DOCTYPE HTML>\n<html lang="en">\n<body><h1>Error response</h1><p>Error code: 501</p></body>\n</html>\n';
const IN_LAB =
  "Questions need Whybook's server extension, which this Jupyter server does not run.";
const IN_LITE =
  "Questions need Whybook's server extension, and JupyterLite has no server.";
const CELLS: IBenchCell[] = [
  { id: 'a', source: 'visits = pd.read_csv("visits.csv")', count: 1 }
];

/** Server settings whose every request gets this answer. */
function answering(
  body: string,
  init: ResponseInit
): ServerConnection.ISettings {
  return ServerConnection.makeSettings({
    baseUrl: 'http://localhost:1/',
    fetch: () => Promise.resolve(new Response(body, init))
  });
}

/** The error of a request to a server that gives this answer. */
function failure(body: string, init: ResponseInit): Promise<unknown> {
  return requestAPI('status', answering(body, init), { method: 'POST' }).then(
    () => null,
    error => error
  );
}

/** A view model whose request for the server's status fails with this error. */
async function viewFailing(error: unknown) {
  const { model } = benchModel(CELLS);
  // The request of the constructor fails first, as no server runs in jest.
  await settle();
  jest.spyOn(model.api, 'status').mockRejectedValue(error);
  model.refreshStatus();
  await settle();
  return model;
}

afterEach(() => {
  PageConfig.setOption('appName', '');
});

describe('requestAPI', () => {
  it("gives an HTML error page's status as the message", async () => {
    const error = await failure(PAGE, {
      status: 501,
      statusText: "Unsupported method ('POST')"
    });
    expect((error as Error).message).toBe(
      "HTTP 501 Unsupported method ('POST')"
    );
  });

  it("gives the message of the extension's JSON error", async () => {
    const error = await failure(
      JSON.stringify({ message: 'No such database' }),
      { status: 404 }
    );
    expect((error as Error).message).toBe('No such database');
  });
});

describe('noWhybookServer', () => {
  it.each([404, 405, 501])('is true for a page of status %d', async status => {
    expect(noWhybookServer(await failure(PAGE, { status }))).toBe(true);
  });

  it("is false for the extension's JSON error", async () => {
    const error = await failure(JSON.stringify({ message: 'Not found' }), {
      status: 404
    });
    expect(noWhybookServer(error)).toBe(false);
  });

  it('is false for a server that cannot be reached', () => {
    const error = new ServerConnection.NetworkError(new TypeError('offline'));
    expect(noWhybookServer(error)).toBe(false);
  });
});

describe('noServerReason', () => {
  it('names JupyterLite there', () => {
    PageConfig.setOption('appName', 'JupyterLite');
    expect(noServerReason('Questions')).toBe(IN_LITE);
  });

  it('names the Jupyter server elsewhere', () => {
    PageConfig.setOption('appName', 'JupyterLab');
    expect(noServerReason('Questions')).toBe(IN_LAB);
  });
});

describe('a view where no Whybook server answers', () => {
  const page = () =>
    new RequestError(new Response(PAGE, { status: 404 }), 'HTTP 404', PAGE);

  it('turns the questions off', async () => {
    const model = await viewFailing(page());
    expect(model.unsupported('questions')).toBe(IN_LAB);
  });

  it('shows why in the Questions section, in place of its instructions', async () => {
    PageConfig.setOption('appName', 'JupyterLite');
    const model = await viewFailing(page());
    const view = await mount(<QuestionsSection model={model} />);
    expect(view.host.querySelector('.jp-Epi-unsupported')?.textContent).toBe(
      IN_LITE
    );
    expect(view.host.querySelector('.jp-Epi-instructions')).toBeNull();
    await view.unmount();
  });

  it('keeps the questions on while the server cannot be reached', async () => {
    const model = await viewFailing(
      new ServerConnection.NetworkError(new TypeError('offline'))
    );
    expect(model.unsupported('questions')).toBeNull();
  });
});

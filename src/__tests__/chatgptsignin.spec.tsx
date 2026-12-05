/**
 * Sign in with ChatGPT in the AI models panel (src/ui/connection.tsx): what
 * goes to OpenAI before the first sign-in, "You're using your ChatGPT plan"
 * once after the first sign-in, "Using ChatGPT plan" with Manage usage under
 * the connected model, and the pause while other people have the notebook
 * open.
 */
import './fakes/quiet';

import { Signal } from '@lumino/signaling';
import * as React from 'react';
import { act } from 'react';
import { createRoot } from 'react-dom/client';

import type { IChatGPTState, IConnectionState } from '../model/api';
import { DEFAULT_MODELS } from '../model/models';
import { ConnectionSection } from '../ui/connection';
import { button } from './fakes/bench-render';

const USAGE = 'https://chatgpt.com/settings/usage';

function stateOf(
  plan: Partial<IChatGPTState>,
  signedIn: boolean,
  connected = false
): IConnectionState {
  return {
    connection: {
      provider: connected ? 'chatgpt' : 'none',
      model: connected ? 'gpt-6.2-sol' : null,
      base_url: null,
      local: false
    },
    readiness: {
      available: connected,
      cli: null,
      credential: null,
      reason: connected ? null : 'no model is connected',
      setup: null,
      provider: connected ? 'chatgpt' : 'none',
      model: connected ? 'gpt-6.2-sol' : null,
      label: connected ? 'ChatGPT: gpt-6.2-sol' : 'No model connected',
      local: false
    },
    providers: [
      {
        id: 'chatgpt',
        label: 'ChatGPT',
        local: false,
        base_url: 'https://api.openai.com/v1',
        signin: 'chatgpt',
        needs_key: true,
        dev_only: false,
        signed_in: signedIn,
        key_from: signedIn ? 'chatgpt' : null,
        saved: null,
        installed: true
      }
    ],
    huggingface_signin: false,
    models_installed: true,
    chatgpt: {
      offered: true,
      why_not: null,
      accounts: [],
      active: null,
      welcomed: false,
      usage: USAGE,
      ...plan
    }
  };
}

/** The panel with this state, the list of providers open unless `closed`; `run` acts on it and returns what the test reads. */
async function withPanel<T>(
  state: IConnectionState,
  run: (host: HTMLElement, model: any) => Promise<T>,
  closed = false
): Promise<T> {
  const model: any = {
    refreshStatus: () => undefined,
    othersInNotebook: [],
    othersChanged: new Signal({}),
    settings: { models: { ...DEFAULT_MODELS } },
    api: {
      connection: async () => state,
      localServers: async () => ({ servers: [] }),
      chatGPTChoices: jest.fn(async () => state)
    },
    signIns: {
      changed: new Signal({}),
      signedIn: null,
      openRouter: null,
      huggingFace: null,
      chatGPT: null,
      error: null,
      startChatGPT: jest.fn(async () => undefined)
    }
  };
  const host = document.createElement('div');
  document.body.appendChild(host);
  const root = createRoot(host);
  await act(async () => root.render(<ConnectionSection model={model} />));
  if (!closed) {
    const open = Array.from(host.querySelectorAll('button')).find(item =>
      ['Connect a model', 'Change'].includes(item.textContent?.trim() ?? '')
    );
    await act(async () => open?.click());
  }
  try {
    return await run(host, model);
  } finally {
    await act(async () => root.unmount());
    host.remove();
  }
}

describe('Sign in with ChatGPT', () => {
  it('says what goes to OpenAI before the first sign-in, which registers Whybook', async () => {
    const found = await withPanel(stateOf({}, false), async (host, model) => {
      const notes = Array.from(host.querySelectorAll('.jp-Epi-devicecode a'));
      await act(async () => button(host, 'Continue with ChatGPT').click());
      return {
        link: notes
          .find(link => link.textContent === 'What goes to OpenAI')
          ?.getAttribute('href'),
        started: model.signIns.startChatGPT.mock.calls
      };
    });
    expect(found).toEqual({
      link: 'https://github.com/openteams-ai/whybook/blob/main/docs/security.md#your-chatgpt-plan',
      started: [['new']]
    });
  });

  it("shows You're using your ChatGPT plan until the analyst reads it", async () => {
    const active = {
      id: 'oaiapp_1',
      label: 'ana@example.org',
      background: false
    };
    const state = stateOf(
      { accounts: [{ id: 'oaiapp_1', label: 'ana@example.org' }], active },
      true
    );
    const found = await withPanel(state, async (host, model) => {
      const welcome = host.querySelector(
        '.jp-Epi-chatgpt-welcome strong'
      )?.textContent;
      await act(async () => button(host, 'Got it').click());
      return { welcome, sent: model.api.chatGPTChoices.mock.calls };
    });
    expect(found).toEqual({
      welcome: "You're using your ChatGPT plan",
      sent: [[{ welcomed: true }]]
    });
  });

  it('shows Using ChatGPT plan with Manage usage under the connected model, and asks before the background tasks use it', async () => {
    const active = {
      id: 'oaiapp_1',
      label: 'ana@example.org',
      background: false
    };
    const state = stateOf(
      {
        accounts: [{ id: 'oaiapp_1', label: 'ana@example.org' }],
        active,
        welcomed: true
      },
      true,
      true
    );
    const found = await withPanel(
      state,
      async (host, model) => {
        const line = Array.from(
          host.querySelectorAll('.jp-Epi-connection-note')
        ).find(note => note.textContent?.startsWith('Using ChatGPT plan'));
        const box = host.querySelector<HTMLInputElement>(
          '.jp-Epi-ownserver-local input[type="checkbox"]'
        );
        const before = box?.checked;
        await act(async () => box?.click());
        return {
          line: line?.textContent,
          usage: line?.querySelector('a')?.getAttribute('href'),
          before,
          sent: model.api.chatGPTChoices.mock.calls
        };
      },
      true
    );
    expect(found).toEqual({
      line: 'Using ChatGPT plan · Manage usage',
      usage: USAGE,
      before: false,
      sent: [[{ background: true }]]
    });
  });

  it('shows Paused in this notebook once someone else opens it', async () => {
    const active = {
      id: 'oaiapp_1',
      label: 'ana@example.org',
      background: true
    };
    const state = stateOf(
      {
        accounts: [{ id: 'oaiapp_1', label: 'ana@example.org' }],
        active,
        welcomed: true
      },
      true,
      true
    );
    const pause = await withPanel(
      state,
      async (host, model) => {
        model.othersInNotebook = ['Anonymous Io'];
        await act(async () => model.othersChanged.emit(model.othersInNotebook));
        return host.querySelector('.jp-mod-warning[role="status"]')
          ?.textContent;
      },
      true
    );
    expect(pause).toBe(
      'Paused in this notebook while Anonymous Io has it open: your ChatGPT plan serves only you.'
    );
  });
});

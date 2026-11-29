/**
 * The sign-in of Hugging Face in the AI models panel (src/ui/connection.tsx):
 * the panel shows a code, and the address at which the analyst approves it.
 * The address comes from huggingface.co through the server, and the panel
 * draws it as a link only when it starts with https://.
 */
import './fakes/quiet';

import { Signal } from '@lumino/signaling';
import * as React from 'react';
import { act } from 'react';
import { createRoot } from 'react-dom/client';

import type { IDeviceSignIn } from '../model/api';
import { DEFAULT_MODELS } from '../model/models';
import { ConnectionSection } from '../ui/connection';
import { button } from './fakes/bench-render';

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

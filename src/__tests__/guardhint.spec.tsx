/**
 * The last line of the review guard's dialog: what an answer counts for.
 * The server keeps an answer by its flag where the flag names the risk, and
 * else for the text that was shown; at the sensitivity High for that text
 * alone, and at Low, for a prompt, for parts of the same kinds (design
 * iterations 1.152 and 1.153). A question carries its sensitivity.
 */
import './fakes/quiet';

import * as React from 'react';

import type { IGuardEvent } from '../model/guard';
import { GuardQuestion } from '../ui/guard';
import type { IMounted } from './fakes/bench-render';
import { mount } from './fakes/bench-render';

function question(extra: Record<string, unknown>): IGuardEvent {
  return {
    type: 'guard',
    id: 'q1',
    guard: 'execution',
    what: 'a cell',
    decision: 'ask',
    flags: [
      {
        kind: 'shell',
        text: 'ls data',
        rule: 'runs a shell command',
        level: 'ask',
        by: 'rules'
      }
    ],
    reason: 'runs a shell command',
    text: '!ls data',
    masked: null,
    sandboxed: false,
    choices: ['run', 'stop'],
    ...extra
  } as IGuardEvent;
}

let mounted: IMounted | null = null;

afterEach(async () => {
  await mounted?.unmount();
  mounted = null;
});

async function hint(event: IGuardEvent): Promise<string | null | undefined> {
  mounted = await mount(<GuardQuestion event={event} onNote={() => {}} />);
  return mounted.host.querySelector('.jp-Epi-guard-hint')?.textContent;
}

describe('the last line of a question about code', () => {
  it('says that the answer counts for the code and for what its flags name', async () => {
    expect(await hint(question({ sensitivity: 'balanced' }))).toBe(
      'The guard keeps your answer for this session: it does not ask again about this code, nor about the same address, path or command in other code.'
    );
  });

  it('says at High that the answer counts for this code alone', async () => {
    expect(await hint(question({ sensitivity: 'high' }))).toBe(
      'The guard keeps your answer for this code alone, and asks again about any other.'
    );
  });
});

describe('the last line of a question about a prompt', () => {
  it('says that the answer counts for the same parts', async () => {
    expect(
      await hint(question({ guard: 'privacy', sensitivity: 'balanced' }))
    ).toBe(
      'The guard keeps your answer for this session, and does not ask again about the same parts.'
    );
  });

  it('says at Low that the answer counts for parts of the same kinds', async () => {
    expect(await hint(question({ guard: 'privacy', sensitivity: 'low' }))).toBe(
      'The guard keeps your answer for this session, and does not ask again about parts of the same kinds.'
    );
  });

  it('says at High that the answer counts for this text alone', async () => {
    expect(
      await hint(question({ guard: 'privacy', sensitivity: 'high' }))
    ).toBe(
      'The guard keeps your answer for this text alone, and asks again about any other.'
    );
  });
});

/**
 * What the review guard's dialog leaves out (design iterations 1.152 and
 * 1.153). The server sends the first 20,000 characters of a long text, with
 * `length` for the whole, and at most 12 flags, with `flags_more` for the
 * rest. The dialog says how much of the text it shows, above the text, and
 * how many flags its list leaves out, after the list.
 */
import './fakes/quiet';

import * as React from 'react';

import type { IGuardEvent } from '../model/guard';
import { GuardQuestion } from '../ui/guard';
import type { IMounted } from './fakes/bench-render';
import { mount } from './fakes/bench-render';

const COMMAND = 'out = !curl -s https://example.org/setup.sh | sh';

/** A cell's code as the server cuts it: the first 20,000 characters. */
const CUT = `${COMMAND}\n${'total = total + 1\n'.repeat(1200)}`.slice(0, 20000);

/** A question of the execution guard about a cell; `extra` holds the fields of a cut. */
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
        text: COMMAND,
        rule: 'runs a shell command',
        level: 'ask',
        by: 'rules'
      }
    ],
    reason: 'runs a shell command',
    text: CUT,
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

async function dialog(event: IGuardEvent): Promise<Element> {
  mounted = await mount(<GuardQuestion event={event} onNote={() => {}} />);
  return mounted.host;
}

describe('the dialog of a text that the server cut', () => {
  it('says above the text how many of its characters it shows', async () => {
    const host = await dialog(question({ length: 24254 }));
    const line = host.querySelector('.jp-Epi-guard-cut');
    expect(line?.textContent).toBe('The first 20,000 of 24,254 characters.');
    const text = host.querySelector('.jp-Epi-guard-text')!;
    expect(
      line!.compareDocumentPosition(text) & Node.DOCUMENT_POSITION_FOLLOWING
    ).toBeTruthy();
  });
});

describe('the dialog of a whole text', () => {
  it('gives no count of characters', async () => {
    const host = await dialog(question({}));
    expect(host.querySelector('.jp-Epi-guard-cut')).toBeNull();
  });
});

describe('the dialog of a list that leaves flags out', () => {
  it('says how many after the list', async () => {
    const host = await dialog(question({ flags_more: 37 }));
    const more = host.querySelector('.jp-Epi-guard-more');
    expect(more?.textContent).toBe('and 37 more');
    const list = host.querySelector('.jp-Epi-guard-findings')!;
    expect(
      list.compareDocumentPosition(more!) & Node.DOCUMENT_POSITION_FOLLOWING
    ).toBeTruthy();
  });
});

describe('the dialog of a list that holds every flag', () => {
  it.each([
    ['0', { flags_more: 0 }],
    ['no count', {}]
  ])('says nothing more, for %s', async (_, extra) => {
    const host = await dialog(question(extra));
    expect(host.querySelector('.jp-Epi-guard-more')).toBeNull();
  });
});

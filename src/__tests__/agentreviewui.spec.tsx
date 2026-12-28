/**
 * The card of an agent's review in the Check-up (src/ui/agentreview.tsx):
 * when it can be asked, what shows while it runs, and its findings.
 */
import './fakes/quiet';

import * as React from 'react';

import type { IFindingRecord } from '../tokens';
import { ReviewByAgent } from '../ui/agentreview';
import { benchModel } from './fakes/bench-fake';
import { button, mount, settle, step } from './fakes/bench-render';

const PATH = 'study/pain.review.ipynb';

function finding(changes: Partial<IFindingRecord> = {}): IFindingRecord {
  return {
    question: 'Does the effect hold for patients who finished?',
    choice: 'All patients',
    other: 'Patients who finished',
    cell: '[4]',
    cell_id: 'fit',
    estimate: 'p-value of arm B',
    first: {
      cell: '[4]',
      cell_id: 'fit',
      in: 'analyst',
      text: '0.021',
      found: true
    },
    second: {
      cell: '[7]',
      cell_id: 'other-fit',
      in: 'review',
      text: '0.310',
      found: true
    },
    verdict: 'changes',
    why: 'The effect is not significant.',
    ...changes
  };
}

/** The card of a notebook whose last review has these findings, with a model connected or without one. */
async function card(findings: IFindingRecord[] | null, connected = true) {
  const { model, nb } = benchModel([{ id: 'fit', source: 'fit', count: 4 }]);
  if (findings) {
    nb.setMetadata('whybook', {
      agent_runs: {
        r1: {
          question: 'Which choices change the results?',
          state: 'done',
          at: '2026-12-22T10:00:00Z',
          cells: [],
          steps: [],
          review: {
            notebook: PATH,
            findings,
            answer: 'The effect in [4] is not in Review [7].'
          }
        }
      }
    });
  }
  // The status request of the fake server fails first.
  await settle();
  (model as any).status = {
    claude_available: connected,
    claude: { available: connected, reason: null, setup: null, priced: true },
    local_models: []
  };
  model.reviewOff = () => null;
  const shown: unknown[][] = [];
  model.runs.host = {
    show: async (...args: unknown[]) => void shown.push(args),
    modelOf: () => null
  } as any;
  const view = await mount(<ReviewByAgent model={model} />);
  return { model, view, shown };
}

const texts = (host: Element, selector: string) =>
  Array.from(host.querySelectorAll(selector)).map(node => node.textContent);

describe("the card of an agent's review", () => {
  it('asks for a review', async () => {
    const { model, view } = await card(null);
    const ask = jest.fn(async () => undefined);
    model.askReview = ask;
    await step(() => button(view.host, 'Ask').click());
    expect(ask).toHaveBeenCalledTimes(1);
    await view.unmount();
  });

  it('gives the reason while a review cannot be asked', async () => {
    const { model, view } = await card(null);
    model.reviewOff = () => 'the data is kept on this machine';
    (model as any)._emit();
    await settle();
    expect(button(view.host, 'Ask').disabled).toBe(true);
    expect(view.host.textContent).toContain(
      'Not available: the data is kept on this machine.'
    );
    await view.unmount();
  });

  it('does not show without a model', async () => {
    const { view } = await card(null, false);
    expect(view.host.textContent).toBe('');
    await view.unmount();
  });

  it('shows the findings of the last review without Ask while no model is connected', async () => {
    const { view } = await card([finding()], false);
    expect(texts(view.host, '.jp-Epi-review-sides tr')).toHaveLength(2);
    expect(view.host.textContent).not.toContain('Ask');
    await view.unmount();
  });

  it('shows the number under each choice, with the cell that prints it', async () => {
    const { view } = await card([finding()]);
    expect(texts(view.host, '.jp-Epi-review-sides tr')).toEqual([
      'Now0.021 [4]All patients',
      'Instead0.310 Review [7]Patients who finished'
    ]);
    await view.unmount();
  });

  it('folds the results that hold under those that change', async () => {
    const { view } = await card([finding(), finding({ verdict: 'holds' })]);
    const folded = view.host.querySelector('details')!;
    expect(folded.open).toBe(false);
    expect(folded.querySelector('summary')?.textContent).toBe(
      '1 check in which the result holds'
    );
    await view.unmount();
  });

  it('opens the results that hold when no result changes', async () => {
    const { view } = await card([finding({ verdict: 'holds' })]);
    expect(view.host.querySelector('details')?.open).toBe(true);
    await view.unmount();
  });

  it("shows the review's cell in the review's notebook", async () => {
    const { view, shown } = await card([finding()]);
    await step(() => button(view.host, 'Review [7]').click());
    expect(shown).toEqual([[PATH, 'other-fit']]);
    await view.unmount();
  });

  it('marks a number that its output does not print', async () => {
    const wrong = finding();
    wrong.second.found = false;
    const { view } = await card([wrong]);
    expect(texts(view.host, '.jp-Epi-review-unchecked')).toEqual([
      ' not in the output'
    ]);
    await view.unmount();
  });

  it("does not link the review's cell in the answer to a cell of this notebook", async () => {
    const { model, view } = await card([
      finding({ cell: '[7]', cell_id: 'fit' })
    ]);
    const cell = model.cells()[0];
    expect(cell.label).toBe('[4]');
    const answer = view.host.querySelector('.jp-Epi-review-answer')!;
    expect(texts(answer, 'button')).toEqual(['[4]']);
    await view.unmount();
  });
});

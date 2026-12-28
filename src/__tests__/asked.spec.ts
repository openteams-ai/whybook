import './fakes/quiet';

import { countAsked } from '../model/asked';
import type { IAskedQuestion } from '../tokens';
import { benchModel } from './fakes/bench-fake';

const question = (id: string): IAskedQuestion => ({
  id,
  text: `Question ${id}`,
  type: 'association'
});

describe('countAsked', () => {
  it('counts a question once its cell ran without an error', () => {
    const { asked, failed } = countAsked(
      [question('a'), question('b'), question('c')],
      [
        { question: question('a'), ran: true, failed: false },
        { question: question('b'), ran: true, failed: true },
        // Still written or run: no count yet.
        { question: question('c'), ran: false, failed: false }
      ]
    );
    expect(asked.map(q => q.id)).toEqual(['a']);
    expect(failed.map(q => q.id)).toEqual(['b']);
  });

  it('keeps a question whose answer the AI could not write out, and counts an answer without a cell of its own', () => {
    const { asked, failed } = countAsked(
      [
        // "Claude Code not found": no cell was added.
        { ...question('failed'), outcome: 'failed' },
        // An edit in place, or a preview: the log says that it ran.
        { ...question('edit'), outcome: 'ran' },
        // Still written or run: no cell ran for it, and the log has no outcome.
        question('writing')
      ],
      []
    );
    expect(asked.map(q => q.id)).toEqual(['edit']);
    expect(failed.map(q => q.id)).toEqual(['failed']);
  });

  it('counts a failed answer whose cell ran again without an error', () => {
    const { asked, failed } = countAsked(
      [{ ...question('a'), outcome: 'failed' }],
      [{ question: question('a'), ran: true, failed: false }]
    );
    expect(asked.map(q => q.id)).toEqual(['a']);
    expect(failed).toEqual([]);
  });

  it("counts the questions of a notebook's cells that the log does not keep, as the demos have", () => {
    const { asked } = countAsked(
      [],
      [{ question: question('demo'), ran: true, failed: false }]
    );
    expect(asked.map(q => q.id)).toEqual(['demo']);
  });
});

describe('A question that another tool wrote into the metadata of a cell', () => {
  const TEXT = 'Is age associated with pain?';
  const asked = (question: Record<string, unknown>) =>
    benchModel([{ id: 'a', count: 1, meta: { question } }]).model.asked();

  it('gets the ID of a typed question when it has none', () => {
    expect(asked({ text: TEXT, type: 'causal' })).toEqual([
      { id: `own:${TEXT}`, text: TEXT, type: 'causal' }
    ]);
  });

  it('gets the type that its words give when it has none', () => {
    expect(asked({ id: 'q1', text: TEXT })).toEqual([
      { id: 'q1', text: TEXT, type: 'association' }
    ]);
  });

  it('is left out when it has no text', () => {
    expect(asked({ type: 'causal' })).toEqual([]);
  });

  it('counts apart from another question without an ID', () => {
    const { model } = benchModel(
      ['How old are they?', 'How many are there?'].map((text, i) => ({
        id: `c${i}`,
        count: i + 1,
        meta: { question: { text, type: 'descriptive' } }
      }))
    );
    expect(model.askedCounts().asked).toHaveLength(2);
  });
});

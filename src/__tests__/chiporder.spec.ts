/**
 * The chips of a card in their order (design iteration 1.165): the layout
 * of a figure, the options that silence warnings and the values that name
 * what a call works on show after the other chips of the card, as the
 * kernel's analysis lists them now, and also from an analysis that a
 * notebook kept before. In the fetal gut notebook, `nrows 2`, `ncols 1` and
 * `sharex True` of `plt.subplots` came before the values of the cell.
 */
import './fakes/quiet';

import type { IDecision } from '../tokens';
import { benchModel } from './fakes/bench-fake';

const literal = (name: string, value: string, fn: string | null) => ({
  name,
  value,
  provenance: 'literal' as const,
  param: fn ? name : null,
  function: fn
});

const KEPT: IDecision[] = [
  literal('nrows', '2', 'subplots'),
  literal('ncols', '1', 'subplots'),
  literal('sharex', 'True', 'subplots'),
  literal('SPLIT', '80.5', null)
];

describe('the chips of a card', () => {
  it('show the layout of a figure after the other values, from the decisions that a notebook kept', () => {
    const { model } = benchModel([
      {
        id: 'pca',
        source:
          'fig, axes = plt.subplots(2, 1, figsize=(9, 5), sharex=True)\nSPLIT = 80.5',
        count: 8,
        meta: { decisions: KEPT }
      }
    ]);
    expect(
      model
        .cells()[0]
        .decisions.map(decision => `${decision.name} ${decision.value}`)
    ).toEqual(['SPLIT 80.5', 'nrows 2', 'ncols 1', 'sharex True']);
    model.dispose();
  });
});

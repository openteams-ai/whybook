/**
 * Names in backticks, words between two asterisks and points in an agent's
 * answer: the view draws each pair as inline code or in bold, and the points
 * as a list, and leaves the rest of the text as the model wrote it.
 */
import './fakes/quiet';

import * as React from 'react';

import type { IAgentRun } from '../model/agent';
import { splitBold, splitCode, splitPoints } from '../model/inlinecode';
import { AgentRunView } from '../ui/agent';
import { benchModel } from './fakes/bench-fake';
import { mount, settle } from './fakes/bench-render';

/** The strip of a run that ended with this answer, in a notebook with the cells [1] and [8]. */
async function answered(answer: string) {
  const { model } = benchModel([
    { id: 'a', source: 'import pandas as pd', count: 1 },
    { id: 'b', source: 'shares = 0.333', count: 8 }
  ]);
  const run = {
    id: 'r1',
    stripId: 'b',
    question: 'What share felt sad or hopeless?',
    anchor: 'b',
    state: 'done',
    steps: [],
    notes: [],
    thinking: null,
    answer,
    answerCells: ['[8]'],
    followUp: [],
    by: null,
    costUsd: 0.01,
    error: null,
    started: Date.now(),
    keepLocal: false
  } as unknown as IAgentRun;
  const view = await mount(
    <AgentRunView model={model} run={run} place="card" />
  );
  await settle();
  return { view, text: view.host.querySelector('.jp-Epi-agentrun-text')! };
}

const texts = (elements: Iterable<Element>) =>
  Array.from(elements).map(element => element.textContent);

describe('inline code in a text that a model wrote', () => {
  it('cuts the text around each pair of backticks', () => {
    expect(
      splitCode('With strata by `stratum` and clusters by `psu`, 33.3%.')
    ).toEqual([
      'With strata by ',
      'stratum',
      ' and clusters by ',
      'psu',
      ', 33.3%.'
    ]);
  });

  it('leaves a backtick without its pair, an empty pair and a fenced block as they are', () => {
    expect(splitCode('A lone ` mark')).toEqual(['A lone ` mark']);
    expect(splitCode('An empty `` pair')).toEqual(['An empty `` pair']);
    expect(splitCode('```python\nx = 1\n```')).toEqual([
      '```python\nx = 1\n```'
    ]);
  });

  it('cuts the text around each pair of two asterisks, as Markdown marks bold', () => {
    expect(splitBold('The clearest are **age** and **sex**.')).toEqual([
      'The clearest are ',
      'age',
      ' and ',
      'sex',
      '.'
    ]);
    expect(splitBold('about **1.14 kg** had they kept smoking')).toEqual([
      'about ',
      '1.14 kg',
      ' had they kept smoking'
    ]);
  });

  it('leaves asterisks with a space inside them, or without their pair, as they are', () => {
    expect(splitBold('x ** 2 and y ** 3')).toEqual(['x ** 2 and y ** 3']);
    expect(splitBold('a lone ** mark')).toEqual(['a lone ** mark']);
    expect(splitBold('an empty **** pair')).toEqual(['an empty **** pair']);
  });

  it("draws the names of an agent's answer as code, and keeps its cell links", async () => {
    const { view, text } = await answered(
      'With strata by `stratum` and clusters by `psu`, **33.3%** felt sad or hopeless [8]. `**` in code stays, and so does a lone ` mark.'
    );
    expect(texts(text.querySelectorAll('code.jp-Epi-inlinecode'))).toEqual([
      'stratum',
      'psu',
      '**'
    ]);
    expect(texts(text.querySelectorAll('strong'))).toEqual(['33.3%']);
    expect(text.textContent).toBe(
      'With strata by stratum and clusters by psu, 33.3% felt sad or hopeless [8]. ** in code stays, and so does a lone ` mark.'
    );
    expect(text.querySelector('.jp-Epi-agentrun-cell')?.textContent).toBe(
      '[8]'
    );
    await view.unmount();
  });
});

describe('the points of an answer', () => {
  it.each(['-', '*', '•'])('start with a "%s" on their lines', mark => {
    expect(
      splitPoints(`Two faults:\n${mark} the join\n${mark} the mean`)
    ).toEqual(['Two faults:', { points: ['the join', 'the mean'] }]);
  });

  it('keep their numbers', () => {
    expect(splitPoints('1. the join\n2. the mean')).toEqual([
      { points: ['the join', 'the mean'], start: 1 }
    ]);
  });

  it('keep their numbers around the points of one of them', () => {
    expect(splitPoints('1. the join\n   - repeats rows\n2. the mean')).toEqual([
      { points: ['the join'], start: 1 },
      { points: ['repeats rows'] },
      { points: ['the mean'], start: 2 }
    ]);
  });

  it('go on in the lines right below them', () => {
    expect(splitPoints('- the join\n  repeats rows\n- the mean')).toEqual([
      { points: ['the join repeats rows', 'the mean'] }
    ]);
  });

  it('end at a blank line before a sentence, and not at one before a point', () => {
    expect(splitPoints('- the join\n\n- the mean\n\nThe rest holds.')).toEqual([
      { points: ['the join', 'the mean'] },
      'The rest holds.'
    ]);
  });

  it.each([
    'A change of -0.5 - and no more.',
    '-0.5 is the change.',
    '12 of 40 rows are gone.',
    '**33.3%** felt sad.'
  ])('are not in "%s"', text => {
    expect(splitPoints(text)).toEqual([text]);
  });

  it('leave a sentence on two lines whole', () => {
    expect(splitPoints('The join repeats\nthe rows of patients.')).toEqual([
      'The join repeats the rows of patients.'
    ]);
  });

  it('are drawn as a list, with a link in each to its cell', async () => {
    const { view, text } = await answered(
      'Two faults:\n- [1]: the join repeats rows.\n- [8]: the `mean` skips them.'
    );
    expect(texts(text.querySelectorAll('ul > li'))).toEqual([
      '[1]: the join repeats rows.',
      '[8]: the mean skips them.'
    ]);
    expect(texts(text.querySelectorAll('li .jp-Epi-agentrun-cell'))).toEqual([
      '[1]',
      '[8]'
    ]);
    await view.unmount();
  });
});

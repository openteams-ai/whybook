/**
 * The findings of an agent's review of the notebook (src/model/agentreview.ts):
 * their order, their numbers, and the text cell that holds them.
 */
import type { IRawFinding } from '../model/agentreview';
import {
  buildFindings,
  findingNumber,
  findingsMarkdown,
  reviewNotebookName
} from '../model/agentreview';

const FIRST = [
  { label: '[3]', code: 'fit.params', outputs: 'arm B   -0.318   p 0.021' }
];
const REVIEW = [
  { label: '[2]', code: 'fit.params', outputs: 'arm B   -0.104   p 0.310' },
  { label: '[3]', code: 'n', outputs: '56' }
];

function finding(changes: Partial<IRawFinding> = {}): IRawFinding {
  return {
    question: 'Does the effect hold for patients who finished?',
    cell: '[3]',
    choice: 'All patients',
    other: 'Patients who finished',
    estimate: 'p-value of arm B',
    first: { cell: '[3]', value: '0.021' },
    first_in: 'analyst',
    second: { cell: '[2]', value: '0.310' },
    verdict: 'changes',
    why: 'The effect is not significant.',
    ...changes
  };
}

const build = (raw: IRawFinding[] | null | undefined) =>
  buildFindings({
    raw,
    firstCells: FIRST,
    reviewCells: REVIEW,
    idOf: (label, notebook) => `${notebook} ${label}`
  });

describe('the name of the notebook of a review', () => {
  it('goes with the name of the notebook', () => {
    expect(reviewNotebookName('study/cohort.ipynb', ['cohort.ipynb'])).toBe(
      'cohort.review.ipynb'
    );
  });

  it('has a number once the folder has a review', () => {
    expect(
      reviewNotebookName('study/cohort.ipynb', [
        'cohort.review.ipynb',
        'cohort.review-2.ipynb'
      ])
    ).toBe('cohort.review-3.ipynb');
  });
});

describe('the findings of a review', () => {
  it('put those that change a result first, and those that hold last', () => {
    const verdicts = ['holds', 'changes', 'open'].map(verdict =>
      finding({ verdict })
    );
    expect(build(verdicts).map(item => item.verdict)).toEqual([
      'changes',
      'open',
      'holds'
    ]);
  });

  it('look for each number in the notebook that the finding names', () => {
    const [one] = build([finding()]);
    expect(one.first).toEqual({
      cell: '[3]',
      cell_id: 'analyst [3]',
      in: 'analyst',
      text: '0.021',
      found: true
    });
    expect(one.second).toEqual({
      cell: '[2]',
      cell_id: 'review [2]',
      in: 'review',
      text: '0.310',
      found: true
    });
  });

  it("take the first number from the review's notebook when it ran the analyst's choice again", () => {
    const [one] = build([
      finding({ first: { cell: '[3]', value: '56' }, first_in: 'review' })
    ]);
    expect(one.first).toMatchObject({
      in: 'review',
      cell_id: 'review [3]',
      found: true
    });
  });

  it('mark a number that the output of its cell does not print', () => {
    const [one] = build([finding({ second: { cell: '[2]', value: '0.045' } })]);
    expect(one.second.found).toBe(false);
  });

  it('leave out an entry without a question or with an unknown verdict', () => {
    expect(
      build([finding({ question: ' ' }), finding({ verdict: 'maybe' })])
    ).toEqual([]);
  });

  it('are an empty list when the agent gave none', () => {
    expect(build(undefined)).toEqual([]);
  });
});

describe('a number of a finding', () => {
  it('names its cell, with "Review" before a cell of the review', () => {
    const [one] = build([finding()]);
    expect(findingNumber(one.first)).toBe('0.021 ([3])');
    expect(findingNumber(one.second)).toBe('0.310 (Review [2])');
  });

  it('says when the output of the cell does not print it', () => {
    const [one] = build([finding({ second: { cell: '[2]', value: '0.045' } })]);
    expect(findingNumber(one.second)).toBe(
      '0.045 (Review [2]), not found in that output'
    );
  });
});

describe('the text cell of the findings', () => {
  const text = (raw: IRawFinding[]) =>
    findingsMarkdown(
      {
        notebook: 'study/cohort.review.ipynb',
        findings: build(raw),
        answer: 'The effect depends on who counts.'
      },
      'study/cohort.ipynb'
    );

  it('has one row per finding with both choices and both numbers', () => {
    expect(text([finding()])).toContain(
      '| Changes the result | Does the effect hold for patients who finished? The effect is not significant. | All patients: p-value of arm B 0.021 ([3]) | Patients who finished: p-value of arm B 0.310 (Review [2]) |'
    );
  });

  it("ends with the agent's answer", () => {
    expect(text([finding()])).toMatch(
      /The agent's answer\.\*\* The effect depends on who counts\.$/
    );
  });

  it('says that the review has no finding when it has none', () => {
    expect(text([])).toContain('The agent finished without a finding.');
  });
});

import { PathExt } from '@jupyterlab/coreutils';

import type { IFindingRecord, IReviewRecord } from '../tokens';
import type { IComparedCell, IComparedValue } from './crosskernel';
import { cellText, checkedValue, inertMarkdown } from './crosskernel';

/**
 * A review of the notebook by an agent (design iteration 1.179): "Which
 * choices change the results?" makes a notebook beside the first, runs other
 * defensible analyses there, and brings back findings. Each finding names a
 * choice of the analysis, what the review did instead, and one number under
 * each, which Whybook checks against the outputs of the cells it cites.
 */

/** The question that a review answers, as the Check-up asks it. */
export const REVIEW_QUESTION = 'Which choices change the results?';

/** The word before the label of a cell of the review's notebook: Review [7]. */
export const REVIEW_WORD = 'Review';

/** The verdicts, in the order that the findings show. */
export const VERDICTS: IFindingRecord['verdict'][] = [
  'changes',
  'open',
  'holds'
];

/** What each verdict says of a result. */
export const VERDICT_TEXT: Record<IFindingRecord['verdict'], string> = {
  changes: 'Changes the result',
  open: 'The data cannot settle it',
  holds: 'The result holds'
};

/** A finding of finish, as the server passes it on (agent.findings_of). */
export interface IRawFinding {
  question?: unknown;
  cell?: unknown;
  choice?: unknown;
  other?: unknown;
  estimate?: unknown;
  first?: { cell?: unknown; value?: unknown };
  first_in?: unknown;
  second?: { cell?: unknown; value?: unknown };
  verdict?: unknown;
  why?: unknown;
}

/** A name for the notebook of a review that no file of the folder has: cohort.review.ipynb, then cohort.review-2.ipynb. */
export function reviewNotebookName(first: string, taken: string[]): string {
  const stem = PathExt.basename(first, '.ipynb');
  const used = new Set(taken);
  for (let number = 1; ; number++) {
    const name = `${stem}.review${number > 1 ? `-${number}` : ''}.ipynb`;
    if (!used.has(name)) {
      return name;
    }
  }
}

/**
 * The findings of a review, those that change a result first, each with its
 * two numbers checked against the outputs of the cells it cites. `idOf` gives
 * the cell of the analyst's notebook with a label.
 */
export function buildFindings(options: {
  raw: IRawFinding[] | null | undefined;
  firstCells: IComparedCell[];
  reviewCells: IComparedCell[];
  idOf: (label: string, notebook: 'analyst' | 'review') => string | null;
}): IFindingRecord[] {
  const { raw, firstCells, reviewCells, idOf } = options;
  const word = (value: unknown) =>
    typeof value === 'string' ? value.trim() : '';
  const findings = (Array.isArray(raw) ? raw : []).flatMap(
    (item): IFindingRecord[] => {
      const verdict = VERDICTS.find(name => name === item?.verdict);
      if (!verdict || !word(item.question)) {
        return [];
      }
      const own = item.first_in !== 'review';
      const number = (
        value: IComparedValue,
        notebook: 'analyst' | 'review'
      ): IFindingRecord['first'] => ({
        cell: value.cell,
        cell_id: value.cell ? idOf(value.cell, notebook) : null,
        in: notebook,
        text: value.text,
        found: value.found
      });
      const choice = checkedValue({ cell: item.cell }, firstCells).cell;
      return [
        {
          question: word(item.question),
          choice: word(item.choice),
          other: word(item.other),
          estimate: word(item.estimate),
          cell: choice,
          cell_id: choice ? idOf(choice, 'analyst') : null,
          first: number(
            checkedValue(item.first, own ? firstCells : reviewCells),
            own ? 'analyst' : 'review'
          ),
          second: number(checkedValue(item.second, reviewCells), 'review'),
          verdict,
          why: word(item.why)
        }
      ];
    }
  );
  return findings.sort(
    (a, b) => VERDICTS.indexOf(a.verdict) - VERDICTS.indexOf(b.verdict)
  );
}

/** A number of a finding and the cell that prints it: "0.21 (Review [7])". */
export function findingNumber(side: IFindingRecord['first']): string {
  if (side.text === null) {
    return 'no number';
  }
  const shown = side.text.replace(/^-/, '−');
  const cell = side.cell
    ? ` (${side.in === 'review' ? `${REVIEW_WORD} ` : ''}${side.cell})`
    : '';
  return side.found
    ? `${shown}${cell}`
    : `${shown}${cell}, not found in that output`;
}

/**
 * The text cell that Whybook writes under the introduction of the review's
 * notebook: the findings as a table, and the agent's answer.
 */
export function findingsMarkdown(review: IReviewRecord, first: string): string {
  const { findings, answer } = review;
  const name = PathExt.basename(first);
  // No heading: the checks below would count as cells of a section "Findings".
  const lines: string[] = [];
  if (findings.length) {
    lines.push(
      `**Findings.** Each row changes one choice of [${name}](${encodeURI(name)}). A label alone, such as [4], is a cell of that notebook. Whybook looked for each number in the output of its cell.`,
      '',
      '| Verdict | Question | As it is | Instead |',
      '| --- | --- | --- | --- |',
      ...findings.map(finding => {
        const side = (choice: string, value: IFindingRecord['first']) =>
          cellText(
            `${choice}: ${finding.estimate} ${findingNumber(value)}`.trim()
          );
        return `| ${VERDICT_TEXT[finding.verdict]} | ${cellText(finding.question)} ${cellText(finding.why)} | ${side(finding.choice, finding.first)} | ${side(finding.other, finding.second)} |`;
      })
    );
  } else {
    lines.push('The agent finished without a finding.');
  }
  if (answer) {
    lines.push('', `**The agent's answer.** ${answer}`);
  }
  return inertMarkdown(lines.join('\n'), first);
}

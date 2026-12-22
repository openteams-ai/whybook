/**
 * The steps of a cell that changed the rows of a table (design iteration
 * 1.178, src/model/rowchanges.ts): their words, the changes that a notebook
 * keeps, and the chips that show them.
 */
import './fakes/quiet';

import * as React from 'react';
import { renderToStaticMarkup } from 'react-dom/server';

import { decisionChips } from '../model/decisions';
import {
  placedRows,
  reviewLines,
  rowChangesOf,
  rowsDetail,
  rowsLine,
  rowsSentence,
  rowsText,
  stepText
} from '../model/rowchanges';
import type { IDecision, IRowChange } from '../tokens';
import { DecisionChips } from '../ui/common';

/** A left join that repeats the samples of subjects with several diets. */
const REPEATED: IRowChange = {
  line: 11,
  col: 6,
  code: 'merge',
  kind: 'repeated',
  frame: 'df_bs',
  rows: 218,
  out: 390,
  followed: 218,
  gone: 0,
  repeated: 155,
  fewest: 2,
  most: 3
};

const LOST: IRowChange = {
  line: 6,
  col: 20,
  code: 'merge',
  kind: 'lost',
  frame: 'readings',
  rows: 122779,
  out: 121392,
  followed: 122779,
  gone: 1387,
  repeated: 0
};

/** A left join that finds no diet for 150 samples. */
const UNMATCHED: IRowChange = {
  line: 11,
  col: 45,
  code: 'merge',
  kind: 'unmatched',
  frame: 'df_bs',
  rows: 332,
  out: 332,
  followed: 332,
  gone: 0,
  repeated: 0,
  added: 12,
  empty: 150
};

/** A left join that finds no partner for any row. */
const NO_MATCH: IRowChange = { ...UNMATCHED, empty: 332 };

const NONE: IRowChange = {
  line: 2,
  col: 14,
  code: 'visits[visits.age > 90]',
  kind: 'none',
  frame: 'visits',
  rows: 357,
  out: 0
};

const DROPNA: IRowChange = {
  line: 3,
  col: 10,
  code: 'dropna',
  kind: 'fewer',
  frame: 'homes',
  rows: 819,
  out: 700,
  followed: 819,
  gone: 119,
  repeated: 0
};

const decision = (
  name: string,
  value: string,
  func: string,
  ...calls: [number, number][]
): IDecision => ({
  name,
  value,
  provenance: 'library_default',
  param: name,
  function: func,
  calls: calls.map(([line, col]) => ({ line, col, target: null }))
});

const HOW = decision('how', "'any'", 'DataFrame.dropna', [3, 10]);

describe('the words of a step that changed the rows', () => {
  it('count the rows that are repeated, and how many times', () => {
    expect(rowsSentence(REPEATED)).toBe(
      '155 of the 218 rows of df_bs are there 2 to 3 times.'
    );
  });

  it('count the rows that are gone', () => {
    expect(rowsSentence(LOST)).toBe(
      '1,387 of the 122,779 rows of readings are gone.'
    );
  });

  it('count both in one sentence', () => {
    expect(rowsSentence({ ...REPEATED, gone: 1, most: 2 })).toBe(
      '155 of the 218 rows of df_bs are there 2 times, and 1 is gone.'
    );
  });

  it('say that no row is left', () => {
    expect(rowsSentence(NONE)).toBe('None of the 357 rows of visits is left.');
  });

  it('count the rows that a join finds no partner for', () => {
    expect(rowsSentence(UNMATCHED)).toBe(
      '150 of the 332 rows of df_bs have no value in the 12 columns that it adds.'
    );
  });

  it('say that a join finds no partner for any row', () => {
    expect(rowsSentence({ ...NO_MATCH, added: 1 })).toBe(
      'None of the 332 rows of df_bs has a value in the column that it adds.'
    );
  });

  it('name no variable for a table in a chain of calls', () => {
    expect(rowsSentence({ ...LOST, frame: null })).toBe(
      '1,387 of the 122,779 rows that it takes are gone.'
    );
  });

  it('give a share of the rows where the kernel followed a sample', () => {
    expect(
      rowsSentence({ ...LOST, rows: 2000000, followed: 5000, gone: 57 })
    ).toBe(
      'About 1.1% of the 2,000,000 rows of readings are gone, estimated from a sample.'
    );
  });

  it('name the pass of a loop after the first', () => {
    expect(rowsSentence({ ...NONE, pass: 1 })).toBe(
      'None of the 357 rows of visits is left.'
    );
    expect(rowsSentence({ ...NONE, pass: 5 })).toBe(
      'None of the 357 rows of visits is left. This is pass 5 of its loop.'
    );
  });

  it('give the rows of a join once where it kept each of them', () => {
    expect(rowsLine(UNMATCHED)).toBe(
      'merge on line 11: 332 rows. 150 of the 332 rows of df_bs have no value in the 12 columns that it adds.'
    );
  });

  it('begin with the call and its line for the check-up', () => {
    expect(rowsLine(REPEATED)).toBe(
      'merge on line 11: 218 → 390 rows. 155 of the 218 rows of df_bs are there 2 to 3 times.'
    );
  });
});

describe('the change of the rows on a chip', () => {
  const change = (rows: number, out: number): IRowChange => ({
    ...LOST,
    rows,
    out
  });

  it.each([
    ['the rows added', 218, 390, '+172'],
    ['the rows lost', 842, 468, '−374'],
    ['each digit under 10,000', 12000, 2001, '−9,999'],
    ['three digits of thousands', 351, 528725, '+528k'],
    ['three digits of millions', 1, 1234568, '+1.23M']
  ])('is %s', (_name, rows, out, text) => {
    expect(rowsText(change(rows, out))).toBe(text);
  });

  it('says that no row is left', () => {
    expect(rowsText(NONE)).toBe('0 left');
  });

  it('gives both where a join repeats as many rows as it loses', () => {
    const same = { ...REPEATED, rows: 5, out: 5, followed: 5, gone: 2 };
    expect(rowsText(same)).toBe('−2 +2');
  });

  it('scales the rows lost in a sample to the table', () => {
    const same = { ...REPEATED, rows: 80000, out: 80000, followed: 5000 };
    expect(rowsText({ ...same, gone: 50 })).toBe('−800 +800');
  });

  it.each([
    ["panel[panel['rate'].notna() & pa…", 'panel[…]'],
    ['homes.loc[homes.area > 0]', 'homes.loc[…]'],
    ['merge', 'merge']
  ])('follows the code %s as %s', (code, text) => {
    expect(stepText({ ...NONE, code })).toBe(text);
  });
});

describe('the rows before and after in a tooltip', () => {
  it.each([
    ['a gain', 218, 390, '218 → 390 rows (+79%)'],
    ['a loss', 842, 468, '842 → 468 rows (−44%)'],
    ['a small loss', 528725, 528718, '528,725 → 528,718 rows (−0.0013%)'],
    ['almost all rows', 3307, 1, '3,307 → 1 rows (−99.97%)'],
    ['twice the rows', 10, 20, '10 → 20 rows (×2)'],
    ['many times the rows', 351, 528725, '351 → 528,725 rows (×1,506)'],
    ['no change of their number', 5, 5, '5 → 5 rows'],
    ['no row before', 0, 4, '0 → 4 rows'],
    ['no row after', 4, 0, '4 → 0 rows']
  ])('come with the percentage of %s', (_name, rows, out, text) => {
    expect(rowsDetail({ ...LOST, rows, out })[0]).toBe(text);
  });

  it('are left out where the sentence gives them', () => {
    expect(rowsDetail(NONE)).toEqual([rowsSentence(NONE)]);
    expect(rowsDetail(UNMATCHED)).toEqual([rowsSentence(UNMATCHED)]);
  });
});

describe('the changes of rows that a notebook keeps', () => {
  it('come back as the kernel made them', () => {
    const changes = [REPEATED, LOST, NONE, UNMATCHED, DROPNA];
    expect(rowChangesOf(JSON.parse(JSON.stringify(changes)))).toEqual(changes);
  });

  it.each([
    ['no list', { rows: 3 }],
    ['no change', [null]],
    ['a text for a count', [{ ...LOST, rows: '122779' }]],
    ['a negative count', [{ ...LOST, gone: -1 }]],
    ['a kind that no version writes', [{ ...LOST, kind: 'odd' }]],
    ['no count of the rows that were followed', [{ ...LOST, followed: 0 }]],
    ['no count of the rows without a partner', [{ ...UNMATCHED, empty: 0 }]],
    ['code that is no text', [{ ...LOST, code: { toString: 1 } }]]
  ])('leave out %s', (_name, kept) => {
    expect(rowChangesOf(kept)).toEqual([]);
  });
});

describe('the lines that the reviewer reads', () => {
  it('are at most six, and leave out the fewer rows of one table first', () => {
    const steps = [
      DROPNA,
      ...[4, 5, 6, 7, 8].map(line => ({ ...LOST, line })),
      { ...DROPNA, line: 9 }
    ];
    expect(reviewLines(steps).map(line => line.split(':')[0])).toEqual([
      'dropna on line 3',
      ...[4, 5, 6, 7, 8].map(line => `merge on line ${line}`)
    ]);
  });
});

describe('the chips of the rows', () => {
  it('are the chip of a decision of the same call', () => {
    const { on, own } = placedRows([HOW], [DROPNA]);
    expect(on.get(HOW)).toEqual([DROPNA]);
    expect(own).toEqual([]);
    const [chip] = decisionChips([HOW], on);
    expect(chip.rows).toBe('−119');
    expect(chip.tooltip.split('\n').slice(-2)).toEqual([
      '819 → 700 rows (−15%)',
      '119 of the 819 rows of homes are gone.'
    ]);
  });

  it('are on the first decision of a call with two', () => {
    const subset = decision('subset', 'None', 'DataFrame.dropna', [3, 10]);
    expect([...placedRows([HOW, subset], [DROPNA]).on.keys()]).toEqual([HOW]);
  });

  it('are chips of their own without a decision, at most three', () => {
    const steps = [2, 3, 4, 5].map(line => ({ ...LOST, line }));
    expect(placedRows([], steps).own).toEqual(steps.slice(0, 3));
  });

  it('are none for fewer rows of one table without a decision', () => {
    expect(placedRows([], [DROPNA]).own).toEqual([]);
  });

  it('say that a join finds no partner for any row', () => {
    const how = decision('how', "'left'", 'DataFrame.merge', [11, 45]);
    const [chip] = decisionChips([how], placedRows([how], [NO_MATCH]).on);
    expect(chip.rows).toBe('no row matches');
    expect(placedRows([], [NO_MATCH]).own).toEqual([NO_MATCH]);
  });

  it('leave it to the tooltip that a join finds no partner for some rows', () => {
    const how = decision('how', "'left'", 'DataFrame.merge', [11, 45]);
    const [chip] = decisionChips([how], placedRows([how], [UNMATCHED]).on);
    expect(chip.rows).toBeNull();
    expect(chip.tooltip.split('\n')).toContain(
      '150 of the 332 rows of df_bs have no value in the 12 columns that it adds.'
    );
    expect(placedRows([], [UNMATCHED]).own).toEqual([]);
  });

  it('give the line of each call of a decision with several', () => {
    const both = decision('how', "'any'", 'DataFrame.dropna', [3, 10], [4, 8]);
    const steps = [DROPNA, { ...DROPNA, line: 4, col: 8, frame: 'rooms' }];
    const [chip] = decisionChips([both], placedRows([both], steps).on);
    expect(chip.rows).toBe('−119, −119');
    expect(chip.tooltip.split('\n').slice(-2)).toEqual([
      'Line 3: 819 → 700 rows (−15%). 119 of the 819 rows of homes are gone.',
      'Line 4: 819 → 700 rows (−15%). 119 of the 819 rows of rooms are gone.'
    ]);
  });

  it('give the rows of two calls, and a mark for the others', () => {
    const lines = [3, 4, 5].map((line): [number, number] => [line, 10]);
    const all = decision('how', "'any'", 'DataFrame.dropna', ...lines);
    const steps = lines.map(([line]) => ({ ...DROPNA, line }));
    const [chip] = decisionChips([all], placedRows([all], steps).on);
    expect(chip.rows).toBe('−119, −119, …');
  });

  it('stand after a dot where the value ends in a digit', () => {
    const n = decision('n', '100', 'DataFrame.sample', [3, 10]);
    const html = renderToStaticMarkup(
      <DecisionChips
        decisions={[n]}
        rows={[{ ...DROPNA, code: 'sample', rows: 1000, out: 100 }]}
        onClick={() => undefined}
      />
    );
    const box = document.createElement('div');
    box.innerHTML = html;
    expect(box.querySelector('.jp-Epi-chip')?.textContent).toBe('n 100 · −900');
  });

  it('show after the decisions, and are no button', () => {
    const box = document.createElement('div');
    box.innerHTML = renderToStaticMarkup(
      <DecisionChips
        decisions={[HOW]}
        rows={[DROPNA, REPEATED]}
        onClick={() => undefined}
      />
    );
    const chips = [...box.querySelectorAll('.jp-Epi-chip')];
    expect(chips.map(chip => [chip.tagName, chip.textContent])).toEqual([
      ['BUTTON', 'how any −119'],
      ['SPAN', 'merge +172']
    ]);
  });
});

/**
 * What the steps of a cell did to the rows of its tables in the cell's last
 * run (design iteration 1.178), as the kernel counted them while the cell ran
 * (whybook/server/kernel_code/row_counts.py and r/row_counts.R). The analysis
 * of the cell lists them, so the notebook keeps them with it, and a reader
 * sees them without a kernel.
 *
 * The chip of a decision of the same call shows the change, `left join +172`,
 * or a chip of its own does, `merge +172`. Its tooltip gives the rows before
 * and after, `218 → 390 rows (+79%)`, and which rows changed. A call on one
 * table that gives fewer of its rows, such as a dropna, shows them only on the
 * chip of a decision. A left join keeps its rows and may find no partner for
 * them: a chip says so where no row has one, `merge no row matches`. Where some
 * have none, as in a list of states of which few passed a law, only the tooltip
 * of the join's decision and the check-up's reviewer say how many.
 */
import type { IDecision, IRowChange } from '../tokens';

const KINDS = ['none', 'lost', 'repeated', 'unmatched', 'fewer'];

/** The chips that a cell gets for steps that no decision of it covers, at most. */
export const MAX_ROW_CHIPS = 3;

/** The steps that the reviewer reads of one cell, at most. */
const MAX_REVIEW_LINES = 6;

/** The changes of rows that a notebook keeps, without those kept in another form. */
export function rowChangesOf(kept: unknown): IRowChange[] {
  if (!Array.isArray(kept)) {
    return [];
  }
  const whole = (value: unknown) =>
    typeof value === 'number' && Number.isSafeInteger(value) && value >= 0;
  return kept.filter((change): change is IRowChange => {
    if (typeof change !== 'object' || change === null) {
      return false;
    }
    const { line, col, rows, out, code, kind, frame } = change as IRowChange;
    const { followed, gone, repeated, fewest, most } = change as IRowChange;
    const { added, empty } = change as IRowChange;
    return (
      [line, col, rows, out].every(whole) &&
      [followed, gone, repeated, fewest, most, added, empty, change.pass].every(
        value => value === undefined || whole(value)
      ) &&
      typeof code === 'string' &&
      KINDS.includes(kind) &&
      (kind === 'none' || !!followed) &&
      (kind !== 'unmatched' || (!!added && !!empty)) &&
      (frame === undefined || frame === null || typeof frame === 'string')
    );
  });
}

/** A count as the view writes it: 1,387. */
function count(value: number): string {
  return value.toLocaleString('en-US');
}

/** Whether a join found no partner for any row. */
function matchesNone(change: IRowChange): boolean {
  return change.kind === 'unmatched' && change.empty === change.out;
}

/** A count as a chip writes it, with three digits from 10,000 on: 1,387 and 528k. */
function shortCount(value: number): string {
  if (value < 10000) {
    return count(value);
  }
  const compact = new Intl.NumberFormat('en-US', {
    notation: 'compact',
    maximumSignificantDigits: 3
  });
  return compact.format(value).replace('K', 'k');
}

/**
 * The change of the rows on a chip: `+172`, `−374`, or `0 left`. A join that
 * repeats as many rows as it loses shows both, `−2 +2`.
 */
export function rowsText(change: IRowChange): string {
  if (matchesNone(change)) {
    return 'no row matches';
  }
  const { rows, out, gone = 0, followed = rows } = change;
  if (out === 0) {
    return '0 left';
  }
  if (out === rows) {
    const lost = shortCount(Math.round((gone * rows) / followed));
    return `−${lost} +${lost}`;
  }
  return `${out > rows ? '+' : '−'}${shortCount(Math.abs(out - rows))}`;
}

/** The code of a step on a chip of its own: `panel[…]` for a filter of panel, whose tooltip has the condition. */
export function stepText(change: IRowChange): string {
  return change.code.replace(/^([\w.]+)\[.*$/s, '$1[…]');
}

/** The rows before and after a step: `218 → 390 rows`. */
function beforeAfter(change: IRowChange): string {
  return `${count(change.rows)} → ${count(change.out)} rows`;
}

/** The change as a part of the rows before: `+79%`, `−44%`, and `×2.2` from twice the rows on. */
function percentText(change: IRowChange): string {
  const ratio = change.out / change.rows;
  if (ratio >= 2) {
    const factor = ratio >= 10 ? Math.round(ratio) : ratio.toPrecision(2);
    return `×${count(Number(factor))}`;
  }
  const percent = 100 * Math.abs(ratio - 1);
  // Two digits of the smaller part, so that a loss of 99.97% does not read as all rows.
  const smaller = Math.min(percent, 100 - percent);
  const decimals = Math.max(0, 1 - Math.floor(Math.log10(smaller)));
  return `${ratio > 1 ? '+' : '−'}${Number(percent.toFixed(decimals))}%`;
}

/**
 * What a tooltip says of a step, line by line: `218 → 390 rows (+79%)`, and
 * which rows changed. The sentence alone says it where no row is left, and
 * for a join that keeps each row.
 */
export function rowsDetail(change: IRowChange): string[] {
  const sentence = rowsSentence(change);
  if (change.kind === 'none' || change.kind === 'unmatched') {
    return [sentence];
  }
  const { rows, out } = change;
  const changed = rows > 0 && out > 0 && out !== rows;
  const percent = changed ? ` (${percentText(change)})` : '';
  return [`${beforeAfter(change)}${percent}`, sentence];
}

/** The rows of the steps of one chip: of the first two, where it stands for several calls. */
export function rowsTexts(changes: IRowChange[]): string {
  const shown = changes.filter(shows);
  const texts = shown.slice(0, 2).map(rowsText);
  return [...texts, ...(shown.length > 2 ? ['…'] : [])].join(', ');
}

/** A share of the rows that were followed, to two digits: 1.1%. */
function share(part: number, whole: number): string {
  return `${Number(((100 * part) / whole).toPrecision(2))}%`;
}

/** How many times a repeated row is there: `2 times`, `2 to 3 times`. */
function times(change: IRowChange): string {
  const { fewest = 2, most = fewest } = change;
  return fewest === most
    ? `${count(most)} times`
    : `${count(fewest)} to ${count(most)} times`;
}

/**
 * Which rows changed: "155 of the 218 rows of df_bs are there 2 to 3 times."
 * and "1,387 of the 122,779 rows of readings are gone.", or both in one
 * sentence. Of a large table the kernel follows a sample, and the sentence
 * gives the share of its rows. A table without a name, as in a chain of
 * calls, is what the step takes.
 */
export function rowsSentence(change: IRowChange): string {
  const of = change.frame ? `of ${change.frame}` : 'that it takes';
  const pass =
    change.pass && change.pass > 1
      ? ` This is pass ${count(change.pass)} of its loop.`
      : '';
  if (change.kind === 'none') {
    return `None of the ${count(change.rows)} rows ${of} is left.${pass}`;
  }
  if (change.kind === 'unmatched') {
    const { added = 1, empty = 0 } = change;
    const columns =
      added === 1
        ? 'the column that it adds'
        : `the ${count(added)} columns that it adds`;
    const rows = `the ${count(change.rows)} rows ${of}`;
    const have = matchesNone(change)
      ? `None of ${rows} has a value`
      : `${count(empty)} of ${rows} ${empty === 1 ? 'has' : 'have'} no value`;
    return `${have} in ${columns}.${pass}`;
  }
  const { followed = change.rows, repeated = 0, gone = 0 } = change;
  const sampled = followed !== change.rows;
  const part = (rows: number) =>
    sampled ? `about ${share(rows, followed)}` : count(rows);
  const are = (rows: number) => (rows === 1 && !sampled ? 'is' : 'are');
  const parts: string[] = [];
  if (repeated) {
    parts.push(`${are(repeated)} there ${times(change)}`);
  }
  if (gone) {
    parts.push(`${are(gone)} gone`);
  }
  const first = `${part(repeated || gone)} of the ${count(change.rows)} rows ${of} ${parts[0]}`;
  const second = parts.length > 1 ? `, and ${part(gone)} ${parts[1]}` : '';
  const note = sampled ? ', estimated from a sample' : '';
  return `${first.charAt(0).toUpperCase()}${first.slice(1)}${second}${note}.${pass}`;
}

/** A step as the check-up and its reviewer read it: "merge on line 11: 218 → 390 rows. 155 of …". */
export function rowsLine(change: IRowChange): string {
  const counts =
    change.kind === 'unmatched'
      ? `${count(change.out)} rows`
      : beforeAfter(change);
  return `${change.code} on line ${change.line}: ${counts}. ${rowsSentence(change)}`;
}

/** Whether a chip gives the counts of a step: not for a join that finds a partner for some of the rows. */
function shows(change: IRowChange): boolean {
  return change.kind !== 'unmatched' || matchesNone(change);
}

/** Whether a step shows without a decision of its call: `fewer` rows of one table are what many calls are for. */
export function showsAlone(change: IRowChange): boolean {
  return change.kind !== 'fewer' && shows(change);
}

/** What the reviewer reads of the steps of a cell that changed the rows, in the order of the code. */
export function reviewLines(changes: IRowChange[]): string[] {
  const read = new Set(
    [
      ...changes.filter(showsAlone),
      ...changes.filter(change => !showsAlone(change))
    ].slice(0, MAX_REVIEW_LINES)
  );
  return changes.filter(change => read.has(change)).map(rowsLine);
}

/** The changes of rows that the calls of a decision made, in the order of the code. */
export function rowsAt(
  decision: IDecision,
  changes: IRowChange[]
): IRowChange[] {
  const calls = Array.isArray(decision.calls) ? decision.calls : [];
  return changes.filter(change =>
    calls.some(call => call?.line === change.line && call.col === change.col)
  );
}

/**
 * The changes of rows by the chip that shows them: each goes to the first
 * decision of its call, such as `how` of a merge, and the others that show
 * alone get a chip of their own, at most MAX_ROW_CHIPS.
 */
export function placedRows(
  decisions: IDecision[],
  changes: IRowChange[]
): { on: Map<IDecision, IRowChange[]>; own: IRowChange[] } {
  const on = new Map<IDecision, IRowChange[]>();
  let left = changes;
  for (const decision of decisions) {
    const mine = rowsAt(decision, left);
    if (mine.length > 0) {
      on.set(decision, mine);
      left = left.filter(change => !mine.includes(change));
    }
  }
  return { on, own: left.filter(showsAlone).slice(0, MAX_ROW_CHIPS) };
}

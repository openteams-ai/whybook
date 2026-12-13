import type { IColumn } from '../tokens';

/**
 * The widest frame whose columns go to the server with their counts and
 * ranges: a frame of more columns, such as 4,812 proteins, holds measures,
 * and the rules that read the counts ask about columns of groups and IDs.
 */
export const MAX_STATS_COLUMNS = 400;

/** What the server reads of a column beside its tag. */
export interface IColumnStats {
  unique?: number;
  min?: number | string;
  max?: number | string;
}

/**
 * The count of values and the lowest and highest value of each column of a
 * frame, by label, as the kernel lists them, for the rules of the server
 * that ask about a batch and about the order of the samples (design
 * iterations 1.163 and 1.164). Null for a frame of more than
 * MAX_STATS_COLUMNS columns, and for one whose listing counts no column.
 */
export function columnStats(
  columns: IColumn[]
): Record<string, IColumnStats> | null {
  if (columns.length > MAX_STATS_COLUMNS) {
    return null;
  }
  const entries: [string, IColumnStats][] = [];
  for (const column of columns) {
    const stats: IColumnStats = {};
    if (column.unique !== undefined) {
      stats.unique = column.unique;
    }
    if (column.min !== undefined) {
      stats.min = column.min;
    }
    if (column.max !== undefined) {
      stats.max = column.max;
    }
    if (Object.keys(stats).length) {
      entries.push([column.label, stats]);
    }
  }
  return entries.length ? Object.fromEntries(entries) : null;
}

import type { IIdCode, IVariable } from '../tokens';

/** The dates inside the IDs of one variable, as the server reads them. */
export interface IIdCodes {
  /** The IDs of a frame's rows, its index. */
  index?: IIdCode;
  /** Columns of text whose values are IDs, by label. */
  columns?: Record<string, IIdCode>;
  /** The items of a list, a tuple, a set or an array. */
  items?: IIdCode;
}

/**
 * The dates inside IDs that the kernel lists, by variable, for the server's
 * rule of a date code inside sample IDs (design iteration 1.170): a frame's
 * index and its columns, and the items of a sequence. The listing gives
 * where the date sits and how many values it has, and never an ID or a
 * code. Null when no variable holds one.
 */
export function idCodes(
  variables: IVariable[]
): Record<string, IIdCodes> | null {
  const found: Record<string, IIdCodes> = {};
  for (const variable of variables) {
    const entry: IIdCodes = {};
    if (variable.id_code) {
      entry[variable.kind === 'dataframe' ? 'index' : 'items'] =
        variable.id_code;
    }
    const columns = (variable.columns ?? []).filter(column => column.id_code);
    if (columns.length) {
      entry.columns = Object.fromEntries(
        columns.map(column => [column.label, column.id_code!])
      );
    }
    if (Object.keys(entry).length) {
      found[variable.name] = entry;
    }
  }
  return Object.keys(found).length ? found : null;
}

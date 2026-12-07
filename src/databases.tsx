import type { ServerConnection } from '@jupyterlab/services';
import {
  Button,
  ReactWidget,
  caretDownIcon,
  caretRightIcon,
  lockIcon,
  refreshIcon,
  tableRowsIcon
} from '@jupyterlab/ui-components';
import * as React from 'react';

import { databaseIcon } from './icons';
import type { EpiModel } from './model/epimodel';
import { noServerReason, noWhybookServer, requestAPI } from './request';
import type { IItem } from './tokens';
import { setDragItem, useModel } from './ui/common';

interface IDatabase {
  path: string;
  name: string;
  size: number;
}

/** A database of the server's setting c.Whybook.databases: its URL stays on the server. */
interface IConnection {
  name: string;
  variable: string;
  dialect: string | null;
  label: string | null;
  error: string | null;
}

interface ITable {
  name: string;
  /** Outside the default schema of a database on a server. */
  schema?: string | null;
  kind: 'table' | 'view';
  rows: number | null;
  columns: { name: string; type: string }[];
}

interface IListing {
  databases: IDatabase[];
  connections?: IConnection[];
  complete: boolean;
  depth: number;
}

interface ITables {
  tables: ITable[];
  complete?: boolean;
}

/** Where a table is: a SQLite file, or a database of the server's setting. */
interface IWhere {
  path?: string;
  connection?: string;
  schema?: string;
}

/** The item that a table of the panel drags or picks as. */
export function tableItem(where: IWhere, table: string): IItem {
  const label = where.schema ? `${where.schema}.${table}` : table;
  return where.connection
    ? {
        kind: 'table',
        name: `${where.connection}::${label}`,
        label,
        connection: where.connection,
        schema: where.schema,
        table
      }
    : {
        kind: 'table',
        name: `${where.path}::${table}`,
        label: table,
        path: where.path,
        table
      };
}

function formatSize(bytes: number): string {
  return bytes < 1024 * 1024
    ? `${Math.max(1, Math.round(bytes / 1024))} KB`
    : `${(bytes / 1024 / 1024).toFixed(1)} MB`;
}

/**
 * The SQLite files under the server's root and the databases that the
 * server names in c.Whybook.databases, their tables and columns. A table
 * drags onto the Whybook view like a file from the file browser; in the
 * Click way of asking, a click picks it.
 */
function Databases(props: {
  settings: ServerConnection.ISettings;
  model: () => EpiModel | null;
  subscribe: (update: () => void) => () => void;
}): JSX.Element {
  const [listing, setListing] = React.useState<IListing | null>(null);
  const [error, setError] = React.useState<string | null>(null);
  const [tables, setTables] = React.useState<Record<string, ITables | string>>(
    {}
  );
  const [open, setOpen] = React.useState<Set<string>>(new Set());
  const [, setVersion] = React.useState(0);
  React.useEffect(() => props.subscribe(() => setVersion(v => v + 1)), []);
  const model = props.model();
  useModel(model);

  const refresh = async () => {
    setError(null);
    setListing(null);
    setTables({});
    try {
      setListing(await requestAPI<IListing>('databases', props.settings));
    } catch (reason) {
      setError(
        noWhybookServer(reason) ? noServerReason('Databases') : String(reason)
      );
    }
  };
  React.useEffect(() => {
    void refresh();
  }, []);

  /** Opens or closes a row; a database's tables come from `query` the first time. */
  const toggle = async (key: string, query?: string) => {
    const next = new Set(open);
    if (next.has(key)) {
      next.delete(key);
    } else {
      next.add(key);
    }
    setOpen(next);
    if (query && !(key in tables)) {
      try {
        const described = await requestAPI<ITables>(
          `databases/tables?${query}`,
          props.settings
        );
        setTables(current => ({ ...current, [key]: described }));
      } catch (reason) {
        setTables(current => ({ ...current, [key]: String(reason) }));
      }
    }
  };

  const pickable = model?.interaction === 'click';
  const armed = model?.armed;
  const connections = listing?.connections ?? [];
  const empty =
    listing !== null &&
    listing.databases.length === 0 &&
    connections.length === 0;

  const tableRow = (where: IWhere, table: ITable): JSX.Element => {
    const schema = table.schema ?? undefined;
    const item = tableItem({ ...where, schema }, table.name);
    const key = item.name;
    const picked = armed?.kind === 'table' && armed.name === item.name;
    // A count that took too long is of many rows; a database on a server is not counted.
    const rows =
      table.rows !== null
        ? `${table.rows.toLocaleString()} rows`
        : where.connection
          ? ''
          : 'many rows';
    return (
      <li key={key} role="treeitem" aria-expanded={open.has(key)}>
        <div
          className={`jp-Epi-tree-row jp-mod-table${picked ? ' jp-mod-armed' : ''}`}
          data-database={where.path}
          data-connection={where.connection}
          data-schema={schema}
          data-table={table.name}
          draggable
          tabIndex={0}
          title={
            pickable
              ? `Click to pick ${item.label}, then a cell`
              : `Drag ${item.label} onto the notebook or onto a cell`
          }
          onDragStart={event => setDragItem(event, item)}
          onClick={() => {
            if (pickable && model) {
              model.arm(picked ? null : item);
            }
          }}
          onKeyDown={event => {
            if (event.key === 'Enter' && pickable && model) {
              model.arm(picked ? null : item);
            }
          }}
        >
          <button
            className="jp-Epi-tree-caret"
            aria-label={`Columns of ${item.label}`}
            onClick={event => {
              event.stopPropagation();
              void toggle(key);
            }}
          >
            {open.has(key) ? (
              <caretDownIcon.react tag="span" />
            ) : (
              <caretRightIcon.react tag="span" />
            )}
          </button>
          <tableRowsIcon.react tag="span" />
          <span className="jp-Epi-tree-name">{item.label}</span>
          <span className="jp-Epi-tree-meta">
            {table.kind === 'view' ? `view${rows ? ' · ' : ''}` : ''}
            {rows}
          </span>
        </div>
        {open.has(key) && (
          <ul role="group" className="jp-Epi-tree-columns">
            {table.columns.map(column => (
              <li key={column.name} role="treeitem">
                <span className="jp-Epi-tree-name">{column.name}</span>
                <span className="jp-Epi-tree-meta">
                  {column.type.toLowerCase()}
                </span>
              </li>
            ))}
          </ul>
        )}
      </li>
    );
  };

  /** The tables of an open database, or why they cannot be read. */
  const content = (key: string, where: IWhere): JSX.Element | null => {
    const found = tables[key];
    if (found === undefined) {
      return <div className="jp-Epi-empty">Reading the tables…</div>;
    }
    if (typeof found === 'string') {
      return <div className="jp-Epi-error">{found}</div>;
    }
    return (
      <>
        <ul role="group">
          {found.tables.map(table => tableRow(where, table))}
        </ul>
        {found.complete === false && (
          <div className="jp-Epi-caption">Not every table is listed.</div>
        )}
      </>
    );
  };

  return (
    <div className="jp-Epi-section jp-Epi-databases">
      <div className="jp-Epi-section-head">
        <span>Databases</span>
        <Button
          minimal
          small
          className="jp-Epi-databases-refresh"
          title="Look for databases again"
          aria-label="Look for databases again"
          onClick={() => void refresh()}
        >
          <refreshIcon.react tag="span" elementPosition="center" />
        </Button>
      </div>
      {error && <div className="jp-Epi-error">{error}</div>}
      {!listing && !error && (
        <div className="jp-Epi-empty">Looking for databases…</div>
      )}
      {listing && empty && (
        <div className="jp-Epi-databases-empty">
          <databaseIcon.react
            className="jp-Epi-databases-icon"
            tag="div"
            height="40px"
            width="40px"
          />
          <p className="jp-Epi-databases-title">No database found</p>
          <p>
            The panel lists SQLite files (.sqlite, .sqlite3, .db, .db3) up to{' '}
            {listing.depth} folders below the server's root. Drag a table from
            here onto a notebook in Whybook to start an analysis from it.
          </p>
          <p className="jp-Epi-caption">
            A database on a server, such as PostgreSQL, is listed when the
            server's setting c.Whybook.databases names it.
          </p>
        </div>
      )}
      {listing && !empty && (
        <ul className="jp-Epi-tree" role="tree" aria-label="Databases">
          {connections.map(connection => {
            const key = `connection:${connection.name}`;
            const expanded = open.has(key);
            const where = { connection: connection.name };
            return (
              <li key={key} role="treeitem" aria-expanded={expanded}>
                <button
                  className="jp-Epi-tree-row"
                  data-connection={connection.name}
                  onClick={() =>
                    void toggle(
                      key,
                      connection.error
                        ? undefined
                        : `connection=${encodeURIComponent(connection.name)}`
                    )
                  }
                  title={
                    connection.error ??
                    `${connection.label} · the URL is in ${connection.variable}`
                  }
                >
                  {expanded ? (
                    <caretDownIcon.react tag="span" />
                  ) : (
                    <caretRightIcon.react tag="span" />
                  )}
                  <databaseIcon.react tag="span" />
                  <span className="jp-Epi-tree-name">{connection.name}</span>
                  <span className="jp-Epi-tree-meta">
                    {connection.error ? 'not available' : connection.dialect}
                  </span>
                </button>
                {expanded && connection.error && (
                  <div className="jp-Epi-error">{connection.error}</div>
                )}
                {expanded && !connection.error && content(key, where)}
              </li>
            );
          })}
          {listing.databases.map(database => {
            const expanded = open.has(database.path);
            const where = { path: database.path };
            return (
              <li key={database.path} role="treeitem" aria-expanded={expanded}>
                <button
                  className="jp-Epi-tree-row"
                  onClick={() =>
                    void toggle(
                      database.path,
                      `path=${encodeURIComponent(database.path)}`
                    )
                  }
                  title={database.path}
                >
                  {expanded ? (
                    <caretDownIcon.react tag="span" />
                  ) : (
                    <caretRightIcon.react tag="span" />
                  )}
                  <databaseIcon.react tag="span" />
                  <span className="jp-Epi-tree-name">{database.name}</span>
                  <span className="jp-Epi-tree-meta">
                    {formatSize(database.size)}
                  </span>
                </button>
                {expanded && content(database.path, where)}
              </li>
            );
          })}
        </ul>
      )}
      {listing && !empty && (
        <div className="jp-Epi-caption jp-Epi-databases-foot">
          <lockIcon.react tag="span" /> Whybook only reads these databases. Drag
          a table onto the notebook or onto a cell
          {pickable ? ', or click it, then a cell' : ''}.
          {listing.complete
            ? ''
            : ' The search for SQLite files stopped early: not every file is listed.'}
        </div>
      )}
    </div>
  );
}

/**
 * The Databases side panel, under the file browser: the two places an
 * analysis starts from.
 */
export class DatabasesPanel extends ReactWidget {
  constructor(
    private _settings: ServerConnection.ISettings,
    private _model: () => EpiModel | null,
    private _subscribe: (update: () => void) => () => void
  ) {
    super();
    this.id = 'epi-databases';
    this.addClass('jp-Epi');
    this.addClass('jp-Epi-sidebar');
    this.title.icon = databaseIcon;
    this.title.caption = 'Databases';
  }

  render(): JSX.Element {
    return (
      <Databases
        settings={this._settings}
        model={this._model}
        subscribe={this._subscribe}
      />
    );
  }
}

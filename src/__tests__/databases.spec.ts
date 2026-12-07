import { tableItem } from '../databases';

describe('tableItem', () => {
  it('names a table of a SQLite file by the path and the table', () => {
    expect(tableItem({ path: 'data/clinic.sqlite' }, 'visits')).toEqual({
      kind: 'table',
      name: 'data/clinic.sqlite::visits',
      label: 'visits',
      path: 'data/clinic.sqlite',
      table: 'visits'
    });
  });

  it('labels a table of a database on a server with its schema', () => {
    expect(
      tableItem({ connection: 'warehouse', schema: 'sales' }, 'orders')
    ).toEqual({
      kind: 'table',
      name: 'warehouse::sales.orders',
      label: 'sales.orders',
      connection: 'warehouse',
      schema: 'sales',
      table: 'orders'
    });
  });
});

#!/usr/bin/env python3
"""Merge price history from another cs2tracker database into this one.

Use this instead of overwriting when you already have history worth keeping —
the whole point of sending a database to a friend is that he gains your points
without losing his own.

    python tools/import_db.py path\\to\\cs2tracker.db

Nothing is deleted and nothing is overwritten. Rows already present are
skipped, so running it twice changes nothing the second time.

What it merges:
    price_history      our recorded Steam series (deduped on item+source+time)
    skinport_history   the daily Skinport series (deduped on item+time)
    skinport_items     current listings, only for items you do not have
    skinport_sales     sales windows, same rule
    market_index       one row per day, only days you are missing

What it deliberately does NOT touch: your holdings, your cached inventory,
your digest read position, or the Case ROI table (the app re-syncs that daily
on its own).

⚠ Close the app first. SQLite tolerates concurrent readers, but a merge while
the background sync is writing can block for a long time or fail mid-way.
"""
import os
import sqlite3
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DB = os.path.join(ROOT, 'cs2tracker.db')

# table -> (columns that make a row unique)
# price_history has an AUTOINCREMENT id, so identity has to come from the data
# itself: the same item, from the same source, recorded at the same second.
MERGE = {
    'price_history':    ('market_hash', 'source', 'recorded'),
    'skinport_history': ('market_hash', 'ts'),
    'market_index':     ('day',),
    'skinport_items':   ('market_hash',),
    'skinport_sales':   ('market_hash',),
}


def columns(con, table):
    return [r[1] for r in con.execute(f'PRAGMA table_info({table})')]


def merge_table(con, table, keys):
    """INSERT rows from src that this database does not already have."""
    mine = columns(con, table)
    src_cols = [r[1] for r in con.execute(f'PRAGMA src.table_info({table})')]
    if not src_cols:
        return 0, 'not present in the other database'
    shared = [c for c in mine if c in src_cols and c != 'id']
    if not shared:
        return 0, 'no columns in common'
    missing_keys = [k for k in keys if k not in shared]
    if missing_keys:
        return 0, f'cannot identify rows (missing {missing_keys})'
    cols = ', '.join(f'"{c}"' for c in shared)
    on = ' AND '.join(f'main."{table}"."{k}" IS s."{k}"' for k in keys)
    before = con.execute(f'SELECT COUNT(*) FROM main."{table}"').fetchone()[0]
    con.execute(
        f'INSERT INTO main."{table}" ({cols}) '
        f'SELECT {cols} FROM src."{table}" AS s '
        f'WHERE NOT EXISTS (SELECT 1 FROM main."{table}" WHERE {on})')
    after = con.execute(f'SELECT COUNT(*) FROM main."{table}"').fetchone()[0]
    return after - before, None


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        return 2
    other = os.path.abspath(sys.argv[1])
    if not os.path.exists(other):
        print(f'  no such file: {other}')
        return 1
    if os.path.abspath(other) == os.path.abspath(DB):
        print('  that IS this database — nothing to do')
        return 1
    if not os.path.exists(DB):
        print(f'  no database here yet. Just copy the file to:\n    {DB}')
        return 1

    print(f'  merging FROM : {other}')
    print(f'  merging INTO : {DB}')
    print()
    con = sqlite3.connect(DB, timeout=30)
    # Plain path, not a file: URI — ATTACH only accepts URIs when the
    # connection was opened with uri=True, and a Windows path is not a valid
    # URI anyway. Nothing here ever writes to src.
    con.execute("ATTACH DATABASE ? AS src", (other,))
    total = 0
    try:
        con.execute('BEGIN')
        for table, keys in MERGE.items():
            if not columns(con, table):
                print(f'  {table:<20} skipped — not in this database')
                continue
            added, why = merge_table(con, table, keys)
            total += added
            note = f'  ({why})' if why else ''
            print(f'  {table:<20} +{added:,} new row(s){note}')
        con.commit()
    except Exception as e:
        con.rollback()
        print(f'\n  FAILED, nothing changed: {type(e).__name__}: {e}')
        return 1
    finally:
        con.execute('DETACH DATABASE src')
        con.close()

    print(f'\n  {total:,} rows added. Existing rows were left alone.')
    print('  Start the app — the new history is already there.')
    return 0


if __name__ == '__main__':
    sys.exit(main())

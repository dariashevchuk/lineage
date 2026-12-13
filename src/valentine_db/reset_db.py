"""Script 1: put the database back to plain Northwind (no scenarios).

    python src/valentine_db/reset_db.py           # drop whatever scenarios created (seconds)
    python src/valentine_db/reset_db.py --full    # rebuild Northwind from scratch
    python src/valentine_db/reset_db.py --check   # only check that nothing is left over

Quick mode drops every table, view, procedure and function that is not part of Northwind,
drops ##global temp tables, empties DataLineage and restarts GlobalIDSequence.
The _tsf scenarios only create tables, views, procedures and ##global temp tables, so after a
quick reset the database holds the same objects as a fresh one (--check verifies this).
It needs the list of Northwind objects in northwind_objects.json; the first run (or --full)
recreates the database and writes that list.
"""
import argparse

import common


def check(conn, base):
    """Compare the database with plain Northwind: extra objects, missing objects, ##temp tables."""
    now = common.bd.user_objects(conn)
    extra, missing = sorted(now - base), sorted(base - now)
    temps = common.bd.global_temp_tables(conn)
    rows, _ = common.bd.query(conn, "SELECT COUNT(*) FROM DataLineage")
    problems = [f"left over: {extra}"] * bool(extra) + [f"missing: {missing}"] * bool(missing) \
        + [f"##temp tables: {temps}"] * bool(temps) + [f"DataLineage rows: {rows[0][0]}"] * bool(rows[0][0])
    conn.close()
    if problems:
        raise SystemExit("Not plain Northwind. " + "; ".join(problems))
    print(f"OK: plain Northwind, {len(now)} objects, no ##temp tables, DataLineage empty.")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--full", action="store_true", help="drop and recreate the whole database")
    parser.add_argument("--check", action="store_true",
                        help="do not reset; fail if any scenario object or ##temp table is left")
    args = parser.parse_args()

    conn = common.connect()
    base = common.load_base_objects()
    if args.check:
        if base is None or not common.database_exists(conn):
            raise SystemExit("No Northwind object list yet: run reset_db.py --full first.")
        return check(conn, base)
    if args.full or base is None or not common.database_exists(conn):
        print("Recreating Northwind from src/benchmark_tool/db_script.sql ...")
        base = common.full_reset(conn)
    else:
        dropped = common.new_objects(conn, base)
        common.quick_reset(conn, base)
        print(f"Dropped {len(dropped)} scenario objects: {', '.join(n for n, _ in dropped) or '-'}")
    tables = sum(1 for _, t in base if t == "U")
    print(f"Database '{common.bd.db_database}' is plain Northwind: {tables} tables "
          f"(incl. DataLineage, now empty), {len(base)} objects in total.")
    conn.close()


if __name__ == "__main__":
    main()

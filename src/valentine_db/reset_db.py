"""Script 1: put the database back to plain Northwind (no scenarios).

    python src/valentine_db/reset_db.py           # drop whatever scenarios created (seconds)
    python src/valentine_db/reset_db.py --full    # rebuild Northwind from scratch

Quick mode drops every table, view, procedure and function that is not part of Northwind,
drops ##global temp tables, empties DataLineage and restarts GlobalIDSequence.
It needs the list of Northwind objects in northwind_objects.json; the first run (or --full)
recreates the database and writes that list.
"""
import argparse

import common


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--full", action="store_true", help="drop and recreate the whole database")
    args = parser.parse_args()

    conn = common.connect()
    base = common.load_base_objects()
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

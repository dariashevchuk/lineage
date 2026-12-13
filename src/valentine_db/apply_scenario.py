"""Script 2: apply one or more scenarios to the database.

    python src/valentine_db/apply_scenario.py notrans_sel_tsf 4            # reset, then scenario 4
    python src/valentine_db/apply_scenario.py notrans_sel_tsf 1-3 --no-reset
    python src/valentine_db/apply_scenario.py notrans_sel_tsf all          # all 20 of the family
    python src/valentine_db/apply_scenario.py --list                       # show families

By default the database is reset to plain Northwind first (reset_db.py, quick mode), so the
result is "Northwind + exactly this scenario". With --no-reset the scenario is added on top
of what is already there.

Note: ##global temp tables made by a script live only while its connection is open, so they
are gone once this script exits. Everything else (views, tables, procedures, DataLineage rows)
stays in the database.
"""
import argparse

import common


def parse_numbers(spec, family):
    """'4', '1-3', '2,5' or 'all' (every scenario<N>.sql of the family, in order)."""
    if spec.strip().lower() == "all":
        files = (common.SCRIPTS_DIR / family).glob("scenario*.sql")
        return sorted(int(f.stem.removeprefix("scenario")) for f in files)
    return common.bd.parse_numbers(spec)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("family", nargs="?", help="e.g. notrans_sel_tsf")
    parser.add_argument("scenarios", nargs="?", help="number(s): 4, 1-3, 2,5 or all (default: 1)")
    parser.add_argument("--no-reset", action="store_true", help="do not reset to Northwind first")
    parser.add_argument("--list", action="store_true", help="list scenario families and exit")
    args = parser.parse_args()

    if args.list or not args.family:
        for family in common.FAMILIES:
            count = len(list((common.SCRIPTS_DIR / family).glob("scenario*.sql")))
            print(f"{family:20s} {count} scenarios")
        return
    if args.family not in common.FAMILIES:
        raise SystemExit(f"Unknown family '{args.family}'. Use --list.")
    numbers = parse_numbers(args.scenarios or "1", args.family)

    conn = common.connect()
    base = common.load_base_objects()
    if base is None or not common.database_exists(conn):
        print("No Northwind yet, creating it ...")
        base = common.full_reset(conn)
    elif not args.no_reset:
        common.quick_reset(conn, base)
        print("Reset to plain Northwind.")

    for number in numbers:
        common.apply_scenario(conn, args.family, number)
        print(f"Applied {args.family}/scenario{number}")

    created = common.new_objects(conn, base)
    temps = common.bd.global_temp_tables(conn)
    rows, _ = common.bd.query(conn, "SELECT COUNT(*) FROM DataLineage")
    print(f"Objects added by scenarios ({len(created)}):")
    kinds = {"U": "table", "V": "view", "P": "procedure", "FN": "function", "IF": "function", "TF": "function"}
    for name, obj_type in created:
        print(f"  {kinds[obj_type]:9s} {name}")
    for temp in temps:
        print(f"  temp      {temp}   (disappears when this script exits)")
    print(f"DataLineage rows: {rows[0][0]}")
    edges, _ = common.bd.query(conn, "SELECT SourceName, TargetName, COUNT(*) FROM DataLineage "
                                     "GROUP BY SourceName, TargetName ORDER BY MIN(TargetID)")
    print("True lineage (what was made from what):")
    for source, target, count in edges:
        print(f"  {common.bd.normalize_name(source)} -> {common.bd.normalize_name(target)}   ({count} rows)")
    conn.close()


if __name__ == "__main__":
    main()

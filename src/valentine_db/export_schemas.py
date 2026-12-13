"""Task 2: extract the schema of every database object and save it as JSON.

    python src/valentine_db/export_schemas.py                    # Northwind + all 180 scenarios
    python src/valentine_db/export_schemas.py --families notrans_sel_tsf --scenarios 1-3
    python src/valentine_db/export_schemas.py --current          # just what is in the DB now

The SQL Server counterpart of Postgres `\\d+ <table>` is INFORMATION_SCHEMA.COLUMNS: one row
per column with its name, type, length and nullability. We read it for every table, view and
##temp table, add primary/foreign keys, and write one JSON object per database object.

"Complete database" = Northwind plus the objects of every scenario. Scenarios of one family
reuse object names (e.g. several create Final_... tables), so they cannot all live in one
database at once. Instead each scenario is applied on its own (reset -> apply -> read schema),
and the results are collected in one place:

    datasets/valentine_schemas/
        northwind.json                   the 13 Northwind tables (+ views) before any scenario
        <family>/scenario<N>.json        objects that scenario created
        all_objects.json                 everything above in one list, with a "scenario" field
"""
import argparse
import json
import time

import common

bd = common.bd

# SQL Server type -> pandas dtype; this is what Valentine sees when it gets a DataFrame.
PANDAS_TYPES = {
    "int": "Int64", "bigint": "Int64", "smallint": "Int64", "tinyint": "Int64",
    "bit": "boolean",
    "decimal": "float64", "numeric": "float64", "money": "float64", "smallmoney": "float64",
    "float": "float64", "real": "float64",
    "date": "datetime64[ns]", "datetime": "datetime64[ns]", "datetime2": "datetime64[ns]",
    "smalldatetime": "datetime64[ns]", "datetimeoffset": "datetime64[ns]",
}
BINARY_TYPES = {"image", "binary", "varbinary", "timestamp", "rowversion"}

COLUMNS_SQL = """
SELECT TABLE_NAME, COLUMN_NAME, DATA_TYPE, CHARACTER_MAXIMUM_LENGTH,
       NUMERIC_PRECISION, NUMERIC_SCALE, IS_NULLABLE, ORDINAL_POSITION
FROM {db}INFORMATION_SCHEMA.COLUMNS
WHERE TABLE_NAME IN ({names})
ORDER BY TABLE_NAME, ORDINAL_POSITION
"""
PK_SQL = """
SELECT tc.TABLE_NAME, kcu.COLUMN_NAME
FROM INFORMATION_SCHEMA.TABLE_CONSTRAINTS tc
JOIN INFORMATION_SCHEMA.KEY_COLUMN_USAGE kcu
  ON tc.CONSTRAINT_NAME = kcu.CONSTRAINT_NAME AND tc.TABLE_NAME = kcu.TABLE_NAME
WHERE tc.CONSTRAINT_TYPE = 'PRIMARY KEY'
ORDER BY tc.TABLE_NAME, kcu.ORDINAL_POSITION
"""
FK_SQL = """
SELECT OBJECT_NAME(fk.parent_object_id), COL_NAME(fkc.parent_object_id, fkc.parent_column_id),
       OBJECT_NAME(fk.referenced_object_id), COL_NAME(fkc.referenced_object_id, fkc.referenced_column_id)
FROM sys.foreign_keys fk
JOIN sys.foreign_key_columns fkc ON fk.object_id = fkc.constraint_object_id
"""


def sql_list(names):
    return ", ".join("'" + n.replace("'", "''") + "'" for n in names)


def read_schemas(conn, objects, scenario=None):
    """objects: list of (sql_name, kind). Returns one dict per object, in the same order."""
    if not objects:
        return []
    normal = [n for n, k in objects if k != "temp"]
    temps = [n for n, k in objects if k == "temp"]
    rows = []
    if normal:
        rows += bd.query(conn, COLUMNS_SQL.format(db="", names=sql_list(normal)))[0]
    if temps:
        rows += bd.query(conn, COLUMNS_SQL.format(db="tempdb.", names=sql_list(temps)))[0]

    columns = {}
    for table, col, dtype, length, precision, scale, nullable, _ in rows:
        columns.setdefault(table, []).append({
            "name": col,
            "sql_type": dtype,
            "max_length": length,          # -1 means (MAX)
            "precision": precision,
            "scale": scale,
            "nullable": nullable == "YES",
            "pandas_dtype": None if dtype in BINARY_TYPES else PANDAS_TYPES.get(dtype, "string"),
        })
    pks, fks = {}, {}
    for table, col in bd.query(conn, PK_SQL)[0]:
        pks.setdefault(table, []).append(col)
    for table, col, ref_table, ref_col in bd.query(conn, FK_SQL)[0]:
        fks.setdefault(table, []).append({"column": col, "references": f"{ref_table}.{ref_col}"})

    result = []
    for sql_name, kind in objects:
        entry = {"name": bd.normalize_name(sql_name), "kind": kind}
        if scenario:
            entry["scenario"] = scenario
        entry["columns"] = columns.get(sql_name, [])
        entry["primary_key"] = pks.get(sql_name, [])
        entry["foreign_keys"] = fks.get(sql_name, [])
        result.append(entry)
    return result


def objects_to_describe(conn, names_and_types):
    kinds = {"U": "table", "V": "view"}
    objs = [(n, kinds[t]) for n, t in names_and_types if t in kinds and n != bd.LINEAGE_TABLE]
    objs += [(t, "temp") for t in bd.global_temp_tables(conn)]
    return sorted(objs)


def write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--out", default="datasets/valentine_schemas", help="relative to the repo root")
    parser.add_argument("--families", nargs="+", default=common.FAMILIES, choices=common.FAMILIES)
    parser.add_argument("--scenarios", default="1-20")
    parser.add_argument("--current", action="store_true",
                        help="only describe the database as it is now (no reset, no scenarios)")
    args = parser.parse_args()
    out = common.REPO_ROOT / args.out
    conn = common.connect()

    if args.current:
        schemas = read_schemas(conn, objects_to_describe(conn, bd.user_objects(conn)))
        write_json(out / "current.json", schemas)
        print(f"{len(schemas)} objects -> {out / 'current.json'}")
        return

    base = common.load_base_objects()
    if base is None or not common.database_exists(conn):
        base = common.full_reset(conn)
    common.quick_reset(conn, base)
    northwind = read_schemas(conn, objects_to_describe(conn, base))
    write_json(out / "northwind.json", northwind)
    print(f"Northwind: {len(northwind)} objects -> {out / 'northwind.json'}")

    everything = [{**o, "scenario": "northwind"} for o in northwind]
    jobs = [(f, n) for f in args.families for n in bd.parse_numbers(args.scenarios)]
    for i, (family, number) in enumerate(jobs, 1):
        started = time.time()
        common.quick_reset(conn, base)
        label = f"{family}/scenario{number}"
        try:
            common.apply_scenario(conn, family, number)
            status = ""
        except Exception as exc:  # noqa: BLE001 - keep the objects made before the failing batch
            status = f"  FAILED: {str(exc).strip().splitlines()[-1][:120]}"
        # Read while the connection is open, so ##temp tables still exist.
        schemas = read_schemas(conn, objects_to_describe(conn, common.new_objects(conn, base)), label)
        write_json(out / family / f"scenario{number}.json", schemas)
        everything += schemas
        print(f"[{i}/{len(jobs)}] {label}: {len(schemas)} objects, {time.time() - started:.1f}s{status}")

    common.quick_reset(conn, base)
    write_json(out / "all_objects.json", everything)
    print(f"Done: {len(everything)} objects in total -> {out / 'all_objects.json'}")
    conn.close()


if __name__ == "__main__":
    main()

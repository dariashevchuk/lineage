"""Build the Valentine lineage benchmark from the *_tsf scenarios.

For every scenario script the builder
  1. resets the database to plain Northwind (drops objects made by the previous scenario,
     empties DataLineage, restarts GlobalIDSequence),
  2. runs the script on one connection,
  3. exports, on that same connection, every table and view the script created, including
     ##global temp tables (they disappear when the connection closes),
  4. writes the table-level ground truth: distinct (SourceName, TargetName) from DataLineage.

Northwind base tables are exported once to <out>/base/ and referenced by every scenario.
Run from anywhere:
    python src/valentine_data/build_dataset.py                 # all 9 families x 20 scenarios
    python src/valentine_data/build_dataset.py --families notrans_sel_tsf --scenarios 1-3
By default step 1 is a quick reset. With --full-reset the whole database is dropped and
recreated from the Northwind script before every scenario (slow). To check that both resets
give the same dataset, build one family into another folder and compare:
    python src/valentine_data/build_dataset.py --families notrans_sel_tsf --full-reset \
        --out datasets/valentine_fullreset
    diff -r datasets/valentine/notrans_sel_tsf datasets/valentine_fullreset/notrans_sel_tsf
Connection settings come from LINEAGE_DB_HOST / LINEAGE_DB_USER / LINEAGE_DB_PASSWORD
(see src/benchmark_tool/config.py).
"""
import argparse
import contextlib
import io
import os
import re
import sys
import time
from pathlib import Path

import pandas as pd

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "src" / "benchmark_tool"))
os.chdir(REPO_ROOT)  # the benchmark_tool modules use repo-relative paths

import database
from config import db_database

SCRIPTS_DIR = REPO_ROOT / "src" / "SQL_scripts"
TSF_FAMILIES = [f"{kind}_{op}_tsf"
                for op in ("sel", "join", "uni")
                for kind in ("notrans", "linear", "nonlinear")]
LINEAGE_TABLE = "DataLineage"
# Object types the scenarios create, in a drop order that respects dependencies.
DROP_ORDER = [("P", "PROCEDURE"), ("FN", "FUNCTION"), ("IF", "FUNCTION"), ("TF", "FUNCTION"),
              ("V", "VIEW"), ("U", "TABLE")]


# ---------------------------------------------------------------- helpers

def normalize_name(name):
    """'[Order Details]' / 'dbo.Customers' -> 'Order Details' / 'Customers'."""
    name = str(name).strip()
    if name.lower().startswith("dbo."):
        name = name[4:]
    return name.strip("[]").strip()


def file_stem(name):
    """Safe file name: '##TempCustomerBuffer' -> '__TempCustomerBuffer', 'Order Details' -> 'Order_Details'."""
    return re.sub(r"[^0-9A-Za-z_]+", "_", name)


def quote(name):
    return "[" + name.replace("]", "]]") + "]"


def query(conn, sql):
    cur = conn.cursor()
    cur.execute(f"USE {db_database}")
    cur.execute(sql)
    rows = cur.fetchall() if cur.description else []
    description = cur.description or []
    cur.close()
    return rows, description


def execute(conn, sql):
    cur = conn.cursor()
    cur.execute(f"USE {db_database}")
    cur.execute(sql)
    database.drain_results(cur)
    cur.close()


def user_objects(conn):
    rows, _ = query(conn, "SELECT name, RTRIM(type) FROM sys.objects "
                          "WHERE is_ms_shipped = 0 AND type IN ('U','V','P','FN','IF','TF')")
    return {(r[0], r[1]) for r in rows}


def global_temp_tables(conn):
    rows, _ = query(conn, "SELECT name FROM tempdb.sys.tables WHERE name LIKE '##%'")
    return sorted(r[0] for r in rows)


def read_object(conn, sql_name):
    """SELECT * into a DataFrame; binary columns (pictures) are dropped."""
    rows, description = query(conn, f"SELECT * FROM {quote(sql_name)}")
    columns = [d[0] for d in description]
    df = pd.DataFrame.from_records([tuple(r) for r in rows], columns=columns)
    binary = [c for c, d in zip(columns, description) if d[1] in (bytes, bytearray)]
    binary += [c for c in df.columns if c not in binary
               and df[c].map(lambda v: isinstance(v, (bytes, bytearray))).any()]
    return df.drop(columns=binary), binary


def export_object(conn, sql_name, kind, folder, rel_prefix=""):
    name = normalize_name(sql_name)
    df, binary = read_object(conn, sql_name)
    file_name = file_stem(name) + ".csv"
    df.to_csv(folder / file_name, index=False)
    return {"name": name, "kind": kind, "file": rel_prefix + file_name,
            "rows": len(df), "cols": df.shape[1], "dropped_binary_cols": ";".join(binary)}


# ---------------------------------------------------------------- database state

def setup_database(conn):
    with contextlib.redirect_stdout(io.StringIO()):
        database.clean_database(conn)
        database.clear_lineage_structures(conn)


def reset_to_base(conn, base_objects):
    """Drop everything the previous scenario created and empty the lineage log."""
    for temp in global_temp_tables(conn):
        execute(conn, f"DROP TABLE tempdb..{quote(temp)}")
    leftovers = sorted(user_objects(conn) - base_objects, key=lambda o: [t for t, _ in DROP_ORDER].index(o[1]))
    # Retry because foreign keys between new tables can block a single pass.
    for _ in range(5):
        if not leftovers:
            break
        failed = []
        for name, obj_type in leftovers:
            keyword = dict(DROP_ORDER)[obj_type]
            try:
                execute(conn, f"DROP {keyword} {quote(name)}")
            except Exception:  # noqa: BLE001
                failed.append((name, obj_type))
        leftovers = failed
    if leftovers:
        raise RuntimeError(f"Could not drop: {leftovers}")
    execute(conn, f"TRUNCATE TABLE {LINEAGE_TABLE}; ALTER SEQUENCE GlobalIDSequence RESTART WITH 1;")


def export_base(conn, out_dir):
    base_dir = out_dir / "base"
    base_dir.mkdir(parents=True, exist_ok=True)
    rows, _ = query(conn, "SELECT name FROM sys.tables WHERE is_ms_shipped = 0")
    manifest = [export_object(conn, r, "base", base_dir)
                for r in sorted(r[0] for r in rows) if r != LINEAGE_TABLE]
    pd.DataFrame(manifest).to_csv(base_dir / "manifest.csv", index=False)
    return manifest


def ground_truth(conn):
    rows, _ = query(conn, f"SELECT SourceName, TargetName, COUNT(*) FROM {LINEAGE_TABLE} "
                          "GROUP BY SourceName, TargetName")
    gt = pd.DataFrame([(normalize_name(s), normalize_name(t), n) for s, t, n in rows],
                      columns=["source", "target", "row_links"])
    return (gt.groupby(["source", "target"], as_index=False)["row_links"].sum()
              .sort_values(["source", "target"]).reset_index(drop=True))


# ---------------------------------------------------------------- one scenario

def run_scenario(conn, family, number, out_dir, base_objects, base_manifest, full_reset=False):
    script_path = SCRIPTS_DIR / family / f"scenario{number}.sql"
    scenario_dir = out_dir / family / f"scenario{number}"
    tables_dir = scenario_dir / "tables"
    tables_dir.mkdir(parents=True, exist_ok=True)
    for old in tables_dir.glob("*.csv"):
        old.unlink()

    started = time.time()
    if full_reset:
        setup_database(conn)          # DROP DATABASE, CREATE DATABASE, Northwind script
        for temp in global_temp_tables(conn):
            execute(conn, f"DROP TABLE tempdb..{quote(temp)}")
        if user_objects(conn) != base_objects:
            raise RuntimeError("a fresh Northwind does not have the expected objects")
    else:
        reset_to_base(conn, base_objects)

    status, error, log = "ok", "", io.StringIO()
    try:
        with contextlib.redirect_stdout(log):
            database.execute_sql_script(conn, script_path.read_text(encoding="utf-8"), verbose=True)
    except Exception as exc:  # noqa: BLE001 - keep what was created before the failing batch
        status, error = "failed", str(exc).strip().splitlines()[-1][:300]
    if status != "ok":
        (scenario_dir / "run.log").write_text(log.getvalue(), encoding="utf-8")
    elif (scenario_dir / "run.log").exists():
        (scenario_dir / "run.log").unlink()

    manifest = []
    new_objects = sorted(user_objects(conn) - base_objects)
    for name, obj_type in new_objects:
        if obj_type in ("U", "V"):
            manifest.append(export_object(conn, name, "table" if obj_type == "U" else "view", tables_dir, "tables/"))
    for temp in global_temp_tables(conn):
        manifest.append(export_object(conn, temp, "temp", tables_dir, "tables/"))
    manifest += [{**m, "file": "../../base/" + m["file"]} for m in base_manifest]

    gt = ground_truth(conn)
    gt.to_csv(scenario_dir / "ground_truth.csv", index=False)
    pd.DataFrame(manifest).to_csv(scenario_dir / "manifest.csv", index=False)

    exported = {m["name"] for m in manifest}
    missing = sorted((set(gt["source"]) | set(gt["target"])) - exported)
    # Objects the script created but left empty (e.g. a filter matching no Northwind rows):
    # they have no DataLineage rows, so they never appear in the ground truth.
    empty = [m["name"] for m in manifest if m["kind"] != "base" and m["rows"] == 0]
    return {"family": family, "scenario": number, "status": status, "error": error,
            "new_objects": sum(1 for m in manifest if m["kind"] != "base"),
            "edges": len(gt), "missing_nodes": ";".join(missing), "empty_objects": ";".join(empty),
            "seconds": round(time.time() - started, 1)}


# ---------------------------------------------------------------- CLI

def parse_numbers(spec):
    numbers = []
    for part in spec.split(","):
        if "-" in part:
            lo, hi = part.split("-")
            numbers += range(int(lo), int(hi) + 1)
        else:
            numbers.append(int(part))
    return numbers


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--out", default="datasets/valentine", help="output folder (relative to the repo root)")
    parser.add_argument("--families", nargs="+", default=TSF_FAMILIES, choices=TSF_FAMILIES)
    parser.add_argument("--scenarios", default="1-20", help="e.g. 1-20 or 4,7")
    parser.add_argument("--keep-db", action="store_true",
                        help="reuse the existing Lineage database instead of recreating Northwind")
    parser.add_argument("--full-reset", action="store_true",
                        help="drop and recreate the database before every scenario, not only the "
                             "objects the previous scenario made")
    args = parser.parse_args()

    out_dir = REPO_ROOT / args.out
    out_dir.mkdir(parents=True, exist_ok=True)
    conn = database.create_connection()
    if not args.keep_db:
        print("Recreating Northwind database...")
        setup_database(conn)
    else:
        execute(conn, f"IF OBJECT_ID('{LINEAGE_TABLE}') IS NULL BEGIN RAISERROR('No lineage structures', 16, 1) END")

    # Everything present before any scenario runs counts as Northwind.
    for temp in global_temp_tables(conn):
        execute(conn, f"DROP TABLE tempdb..{quote(temp)}")
    base_objects = user_objects(conn)
    base_manifest = export_base(conn, out_dir)
    print(f"Exported {len(base_manifest)} Northwind base tables to {out_dir / 'base'}")

    index_path = out_dir / "index.csv"
    index = pd.read_csv(index_path) if index_path.exists() else pd.DataFrame()
    jobs = [(f, n) for f in args.families for n in parse_numbers(args.scenarios)]
    for i, (family, number) in enumerate(jobs, 1):
        result = run_scenario(conn, family, number, out_dir, base_objects, base_manifest,
                              full_reset=args.full_reset)
        flag = "" if result["status"] == "ok" else f"  FAILED: {result['error']}"
        missing = f"  missing: {result['missing_nodes']}" if result["missing_nodes"] else ""
        print(f"[{i}/{len(jobs)}] {family}/scenario{number}: {result['new_objects']} objects, "
              f"{result['edges']} edges, {result['seconds']}s{flag}{missing}")
        if not index.empty:
            index = index[~((index["family"] == family) & (index["scenario"] == number))]
        index = pd.concat([index, pd.DataFrame([result])], ignore_index=True)
        index.sort_values(["family", "scenario"]).to_csv(index_path, index=False)

    reset_to_base(conn, base_objects)
    conn.close()
    ok = (index["status"] == "ok").sum() if not index.empty else 0
    print(f"Done. {ok}/{len(index)} scenarios ok. Index: {index_path}")


if __name__ == "__main__":
    main()

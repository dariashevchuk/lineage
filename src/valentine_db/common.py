"""Shared helpers for the database scripts (reset_db.py, apply_scenario.py, export_schemas.py).

They reuse the connection code of src/benchmark_tool and the reset logic of
src/valentine_data/build_dataset.py, so there is one implementation of each.
Connection settings: LINEAGE_DB_HOST / LINEAGE_DB_USER / LINEAGE_DB_PASSWORD (see README.md).
"""
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "src" / "valentine_data"))

import build_dataset as bd  # noqa: E402  (also puts src/benchmark_tool on sys.path)
import database  # noqa: E402

SCRIPTS_DIR = bd.SCRIPTS_DIR
FAMILIES = bd.TSF_FAMILIES
# Names of every object a fresh Northwind database has; written by `reset_db.py --full`.
BASE_OBJECTS_FILE = Path(__file__).resolve().parent / "northwind_objects.json"


def connect():
    return database.create_connection()


def database_exists(conn):
    cur = conn.cursor()
    cur.execute(f"SELECT DB_ID('{bd.db_database}')")
    exists = cur.fetchone()[0] is not None
    cur.close()
    return exists


def save_base_objects(objects):
    data = sorted([name, obj_type] for name, obj_type in objects)
    BASE_OBJECTS_FILE.write_text(json.dumps(data, indent=1), encoding="utf-8")


def load_base_objects():
    if not BASE_OBJECTS_FILE.exists():
        return None
    return {tuple(item) for item in json.loads(BASE_OBJECTS_FILE.read_text(encoding="utf-8"))}


def full_reset(conn):
    """Drop the Lineage database, create Northwind again, add DataLineage + GlobalIDSequence."""
    bd.setup_database(conn)
    for temp in bd.global_temp_tables(conn):
        bd.execute(conn, f"DROP TABLE tempdb..{bd.quote(temp)}")
    base = bd.user_objects(conn)
    save_base_objects(base)
    return base


def quick_reset(conn, base):
    """Drop only what scenarios added; Northwind tables stay (the _tsf scripts never change them)."""
    bd.reset_to_base(conn, base)


def scenario_path(family, number):
    path = SCRIPTS_DIR / family / f"scenario{number}.sql"
    if not path.exists():
        raise SystemExit(f"No such scenario: {path}")
    return path


def apply_scenario(conn, family, number):
    """Run one scenario script on this connection. Raises on the first failing batch."""
    script = scenario_path(family, number).read_text(encoding="utf-8")
    database.execute_sql_script(conn, script, verbose=True)


def new_objects(conn, base):
    """Tables/views/procedures that are in the database now but not in plain Northwind."""
    return sorted(bd.user_objects(conn) - base)

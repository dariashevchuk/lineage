# Database scripts for the Valentine experiment

Tools to put the Lineage database (SQL Server, Northwind) into the state an experiment needs,
and to extract the schema of every object.

| Script | What it does |
|---|---|
| `reset_db.py` | Script 1: back to plain Northwind (no scenario objects, empty `DataLineage`) |
| `apply_scenario.py` | Script 2: reset, then apply the chosen scenario(s) |
| `export_schemas.py` | Schema of every table/view/##temp table → JSON (Northwind + all 180 scenarios) |
| `valentine_schema.py` | JSON schema → empty DataFrames, the input `valentine_match` accepts; runs a demo match |
| `common.py` | Shared helpers; reuses `src/benchmark_tool` and `src/valentine_data/build_dataset.py` |

Rolling back a single scenario is intentionally not supported: reset, then apply what you need.

## Setup (once)

```bash
docker compose -f src/valentine_data/docker-compose.yml up -d      # SQL Server on 127.0.0.1:1433
python -m venv .venv && . .venv/bin/activate
pip install -r src/valentine_data/requirements.txt
export LINEAGE_DB_HOST=127.0.0.1,1433 LINEAGE_DB_USER=sa LINEAGE_DB_PASSWORD='Lineage_dev_2026!'
```

On an Apple Silicon Mac the SQL Server image runs under emulation: in Docker Desktop enable
*Settings → General → Use Rosetta for x86_64/amd64 emulation*. The Python driver also needs
OpenSSL 3 (`brew install openssl@3`); if it reports "OpenSSL library could not be loaded", run
`export DYLD_LIBRARY_PATH=/opt/homebrew/opt/openssl@3/lib`.

Tested on macOS (Apple Silicon, Docker Desktop): full reset ≈ 20 s, quick reset < 1 s,
`export_schemas.py` for Northwind + 180 scenarios ≈ 4.5 min, 0 failures, 389 objects.

## Usage

```bash
python src/valentine_db/reset_db.py --full                    # first time: create Northwind
python src/valentine_db/apply_scenario.py --list              # the 9 families
python src/valentine_db/apply_scenario.py notrans_sel_tsf 4   # Northwind + notrans_sel_tsf/scenario4
python src/valentine_db/reset_db.py                           # back to Northwind
python src/valentine_db/export_schemas.py                     # all schemas → datasets/valentine_schemas/
python src/valentine_db/valentine_schema.py datasets/valentine_schemas/notrans_sel_tsf/scenario1.json
```

## Schema format

One JSON object per database object (SQL Server's `INFORMATION_SCHEMA.COLUMNS`, the
counterpart of Postgres `\d+`):

```json
{
  "name": "Table_Region1_Territories", "kind": "table",
  "scenario": "notrans_sel_tsf/scenario1",
  "columns": [
    {"name": "LocalID", "sql_type": "int", "max_length": null, "precision": 10, "scale": 0,
     "nullable": true, "pandas_dtype": "Int64"}
  ],
  "primary_key": [], "foreign_keys": []
}
```

Valentine 1.0.1 has no JSON-schema input: `valentine_match` takes a list of pandas DataFrames
and reads the schema (column names, dtypes) from them. `pandas_dtype` is that bridge:
`valentine_schema.schema_to_dataframe()` turns an object into a zero-row DataFrame, which
schema-based matchers (Cupid, Similarity Flooding) can match on directly.

Scenarios of one family reuse object names, so the "complete database" is not built in one go.
`export_schemas.py` applies each scenario on its own (reset → apply → read schema, on one
connection so `##temp` tables are still there) and collects everything in `all_objects.json`.

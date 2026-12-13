"""Turn our JSON schemas into the input Valentine accepts, and run a schema-only match.

Valentine 1.0.1 has no JSON-schema input. valentine_match() takes a list of pandas DataFrames;
it reads column names and dtypes as the schema and, if there are rows, the values as instances.
So the "Valentine format" for a schema is a DataFrame with the right columns and dtypes and
zero rows. This file builds such DataFrames from export_schemas.py output.

    python src/valentine_db/valentine_schema.py datasets/valentine_schemas/notrans_sel_tsf/scenario1.json
"""
import argparse
import json
import sys
from pathlib import Path

import pandas as pd


def schema_to_dataframe(obj):
    """{"name", "columns": [{"name", "pandas_dtype"}...]} -> empty DataFrame with those columns."""
    cols = [c for c in obj["columns"] if c["pandas_dtype"]]   # binary columns are skipped
    return pd.DataFrame({c["name"]: pd.Series(dtype=c["pandas_dtype"]) for c in cols})


def valentine_inputs(objects):
    """List of schema objects -> (list of DataFrames, list of names) for valentine_match."""
    return [schema_to_dataframe(o) for o in objects], [o["name"] for o in objects]


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("scenario_json", help="a <family>/scenario<N>.json file")
    parser.add_argument("--northwind", help="northwind.json (default: next to the family folder)")
    args = parser.parse_args()

    path = Path(args.scenario_json)
    northwind = Path(args.northwind) if args.northwind else path.parent.parent / "northwind.json"
    scenario_objects = json.loads(path.read_text())
    objects = json.loads(northwind.read_text()) + scenario_objects
    new_names = {o["name"] for o in scenario_objects}
    dfs, names = valentine_inputs(objects)
    for df, name in zip(dfs, names):
        print(f"{name:35s} {len(df.columns):2d} columns: " +
              ", ".join(f"{c}:{t}" for c, t in df.dtypes.astype(str).items()))

    from valentine import valentine_match
    from valentine.algorithms import Cupid
    print("\nCupid on schemas only (no data): top 15 matches that involve a scenario object")
    matches = valentine_match(dfs, Cupid(), df_names=names)
    involved = {p: s for p, s in matches.items() if {p.source_table, p.target_table} & new_names}
    top = sorted(involved.items(), key=lambda kv: -kv[1])[:15]
    for pair, score in top:
        print(f"  {score:.2f}  {pair.source_table}.{pair.source_column}  <->  "
              f"{pair.target_table}.{pair.target_column}")


if __name__ == "__main__":
    sys.exit(main())

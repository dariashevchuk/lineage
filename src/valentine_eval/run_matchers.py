"""Step 1: run the 5 Valentine matchers on every built scenario and save column scores.

Output: results/valentine/scores/<family>__scenario<N>__<matcher>.csv with columns
table_1, column_1, table_2, column_2, score.
Pairs where both tables are Northwind base tables are dropped (they are never lineage
candidates in our setup), but every pair involving a derived table is kept.

    python src/valentine_eval/run_matchers.py                      # everything
    python src/valentine_eval/run_matchers.py --families notrans_sel_tsf --scenarios 1 2
    python src/valentine_eval/run_matchers.py --matchers jaccard --workers 4
"""
import argparse
import sys
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

import pandas as pd

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "src" / "valentine_data"))
from load import DEFAULT_ROOT, load_scenario, scenario_index

OUT_DIR = REPO_ROOT / "results" / "valentine" / "scores"


def make_matcher(name):
    from valentine.algorithms import (
        Coma,
        Cupid,
        DistributionBased,
        JaccardDistanceMatcher,
        SimilarityFlooding,
    )
    return {
        "coma": lambda: Coma(use_instances=True),   # names + values
        "cupid": Cupid,
        "similarity_flooding": SimilarityFlooding,
        "distribution": DistributionBased,
        "jaccard": JaccardDistanceMatcher,
    }[name]()


MATCHERS = ["jaccard", "distribution", "cupid", "similarity_flooding", "coma"]


def out_path(family, number, matcher):
    return OUT_DIR / f"{family}__scenario{number}__{matcher}.csv"


def run_one(family, number, matcher):
    from valentine import valentine_match

    tables, _ = load_scenario(DEFAULT_ROOT, family, number)
    manifest = pd.read_csv(Path(DEFAULT_ROOT) / family / f"scenario{number}" / "manifest.csv")
    base = set(manifest.loc[manifest["kind"] == "base", "name"])

    names = list(tables)
    start = time.time()
    matches = valentine_match([tables[n] for n in names], make_matcher(matcher), df_names=names)
    seconds = time.time() - start

    rows = [(p.source_table, p.source_column, p.target_table, p.target_column, float(s))
            for p, s in matches.items()
            if not (p.source_table in base and p.target_table in base)]
    df = pd.DataFrame(rows, columns=["table_1", "column_1", "table_2", "column_2", "score"])
    path = out_path(family, number, matcher)
    tmp = path.with_suffix(".tmp")
    df.to_csv(tmp, index=False)
    tmp.replace(path)          # only finished files get the final name
    return family, number, matcher, len(df), seconds


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--families", nargs="*")
    ap.add_argument("--scenarios", nargs="*", type=int)
    ap.add_argument("--matchers", nargs="*", default=MATCHERS)
    ap.add_argument("--workers", type=int, default=6)
    ap.add_argument("--force", action="store_true", help="recompute existing files")
    args = ap.parse_args()

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    index = scenario_index()
    if args.families:
        index = index[index["family"].isin(args.families)]
    if args.scenarios:
        index = index[index["scenario"].isin(args.scenarios)]

    jobs = [(r.family, int(r.scenario), m) for r in index.itertuples() for m in args.matchers
            if args.force or not out_path(r.family, int(r.scenario), m).exists()]
    print(f"{len(jobs)} jobs ({len(index)} scenarios x {len(args.matchers)} matchers, "
          f"finished ones skipped)", flush=True)

    log = []
    with ProcessPoolExecutor(max_workers=args.workers) as pool:
        futures = {pool.submit(run_one, *job): job for job in jobs}
        for i, fut in enumerate(as_completed(futures), 1):
            family, number, matcher = futures[fut]
            try:
                _, _, _, n, sec = fut.result()
                log.append((family, number, matcher, "ok", n, round(sec, 1), ""))
                print(f"[{i}/{len(jobs)}] {family}/{number} {matcher}: {n} pairs, {sec:.1f}s",
                      flush=True)
            except Exception as e:  # noqa: BLE001 - keep going, report at the end
                log.append((family, number, matcher, "error", 0, 0, repr(e)[:300]))
                print(f"[{i}/{len(jobs)}] {family}/{number} {matcher}: ERROR {e!r}", flush=True)

    log_df = pd.DataFrame(log, columns=["family", "scenario", "matcher", "status",
                                        "pairs", "seconds", "error"])
    log_path = OUT_DIR.parent / "run_log.csv"
    if log_path.exists():
        log_df = pd.concat([pd.read_csv(log_path), log_df])
    log_df.to_csv(log_path, index=False)
    print(f"errors: {(log_df['status'] == 'error').sum()}")


if __name__ == "__main__":
    main()

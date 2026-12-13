"""Step 2: turn Valentine column scores into scored, directed table-to-table lineage edges.

For every scenario and matcher, every ordered pair (A -> B) where B is a derived table
(not a Northwind base table) is a candidate edge "B was made from A". Three scores:

  score_r1    rule 1, table score: share of B's columns whose best match in A is >= tau
              (coverage), plus 0.01 x mean best-match score as a tie-breaker.
              Columns whose name ends in "ID" are left out: derived tables get new IDs.
  score_r12   + rule 2, direction: if A and B are both derived and A is better covered by B
              than B by A, A is more likely the child, so A -> B is halved.
  score_r123  + rule 3, clean-up: if some table M gives A -> M and M -> B both at least as
              strong as A -> B (one strictly), A -> B is a shortcut and is halved.

Rules only demote (x0.5), never delete, so every candidate keeps a score for ranking.

Output: results/valentine/predictions.csv
    python src/valentine_eval/rules.py --tau 0.5
"""
import argparse
from collections import defaultdict
from pathlib import Path

import pandas as pd

REPO_ROOT = Path(__file__).resolve().parents[2]
DATA_ROOT = REPO_ROOT / "datasets" / "valentine"
RESULTS = REPO_ROOT / "results" / "valentine"
SCORES_DIR = RESULTS / "scores"

DEMOTE = 0.5


def is_id(column):
    return str(column).strip().lower().endswith("id")


def scenario_tables(family, number):
    """{name: (kind, rows, [columns])} for the non-empty tables of a scenario."""
    scenario_dir = DATA_ROOT / family / f"scenario{number}"
    manifest = pd.read_csv(scenario_dir / "manifest.csv")
    manifest = manifest[manifest["rows"] > 0]
    out = {}
    for row in manifest.itertuples():
        columns = list(pd.read_csv(scenario_dir / row.file, nrows=0).columns)
        out[row.name] = (row.kind, int(row.rows), columns)
    return out


def best_matches(scores):
    """best[(X, column of X, Y)] = best score of that column against any column of Y."""
    best = defaultdict(float)
    for t1, c1, t2, c2, s in scores.itertuples(index=False):
        if s > best[(t1, c1, t2)]:
            best[(t1, c1, t2)] = s
        if s > best[(t2, c2, t1)]:
            best[(t2, c2, t1)] = s
    return best


def coverage(best, child, child_cols, parent, tau):
    """Rule 1: how much of `child` is explained by `parent`."""
    cols = [c for c in child_cols if not is_id(c)] or child_cols
    vals = [best.get((child, c, parent), 0.0) for c in cols]
    hard = sum(v >= tau for v in vals) / len(vals)
    soft = sum(vals) / len(vals)
    return hard + 0.01 * soft


def score_scenario(tables, scores, tau):
    best = best_matches(scores)
    names = list(tables)
    derived = [n for n in names if tables[n][0] != "base"]

    cov = {(a, b): coverage(best, b, tables[b][2], a, tau)
           for a in names for b in names if a != b}

    # Candidate edges: anything -> derived table.
    r1 = {(a, b): cov[(a, b)] for a in names for b in derived if a != b}

    # Rule 2: direction between two derived tables.
    r12 = dict(r1)
    for (a, b), s in r1.items():
        if tables[a][0] == "base":
            continue          # a base table is never the child
        reverse = cov[(b, a)]
        if s < reverse or (s == reverse and tables[a][1] < tables[b][1]):
            r12[(a, b)] = s * DEMOTE   # a parent rarely has fewer rows than its child

    # Rule 3: drop shortcuts A -> B when a chain A -> M -> B is at least as strong.
    r123 = dict(r12)
    for (a, b), s in r12.items():
        for m in derived:
            if m in (a, b):
                continue
            s_am, s_mb = r12.get((a, m), 0.0), r12.get((m, b), 0.0)
            if s_am >= s and s_mb >= s and (s_am > s or s_mb > s):
                r123[(a, b)] = s * DEMOTE
                break

    return [(a, b, r1[(a, b)], r12[(a, b)], r123[(a, b)]) for (a, b) in r1]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tau", type=float, default=0.5, help="column match threshold")
    args = ap.parse_args()

    index = pd.read_csv(DATA_ROOT / "index.csv")
    matchers = sorted({p.stem.split("__")[2] for p in SCORES_DIR.glob("*.csv")})
    rows, missing = [], 0
    for r in index.itertuples():
        tables = scenario_tables(r.family, r.scenario)
        for matcher in matchers:
            path = SCORES_DIR / f"{r.family}__scenario{r.scenario}__{matcher}.csv"
            if not path.exists():
                missing += 1
                continue
            scores = pd.read_csv(path)
            for a, b, s1, s12, s123 in score_scenario(tables, scores, args.tau):
                rows.append((r.family, r.scenario, matcher, a, b, s1, s12, s123))

    out = pd.DataFrame(rows, columns=["family", "scenario", "matcher", "source", "target",
                                      "score_r1", "score_r12", "score_r123"])
    out.to_csv(RESULTS / "predictions.csv", index=False)
    print(f"{len(out)} candidate edges written, {missing} score files missing")


if __name__ == "__main__":
    main()

"""Step 4: how the matchers treat key attributes (primary/foreign keys), todo.md section 6.

A foreign key such as RegionID has the same values in Territories and Region, so a matcher
gives it a high score even when one relation is not made from the other. Three questions:

1. Inflation (fk_inflation.csv): per matcher, the mean best score of T's key and non-key
   attributes against a candidate S, separately for true and false candidates, and how often
   a false candidate's best attribute is a key.
2. Effect (fk_effect.csv): MRR / AUROC / Hits@1 of each aggregation function with keys kept
   (keys=all), dropped by name (ID suffix) and dropped by the Northwind schema (PK/FK columns).
3. Filter difference (fk_filter_diff.csv): attribute names of derived relations that one
   filter drops and the other keeps.

"Key" in 1 and 3 means a Northwind PK/FK column name (aggregate.schema_key_columns).
Run after aggregate.py and evaluate.py.
    python src/valentine_eval/fk_analysis.py
"""
import sys
from collections import Counter
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from aggregate import load_truth, schema_key_columns
from rules import (
    DATA_ROOT,
    RESULTS,
    SCORES_DIR,
    best_matches,
    is_id,
    scenario_tables,
)

EFFECT_FUNCTIONS = ["sum", "mean", "count_t0.5", "softprod_t0.8", "geomean", "noisy_or", "attr_share"]


def attribute_rows(index, matchers, keys):
    """One row per (scenario, matcher, candidate S -> T, attribute c of T)."""
    truth = load_truth(index)
    true_edges = set(zip(truth["family"], truth["scenario"], truth["source"], truth["target"]))
    rows = []
    for r in index.itertuples():
        tables = scenario_tables(r.family, r.scenario)
        for matcher in matchers:
            best = best_matches(pd.read_csv(SCORES_DIR / f"{r.family}__scenario{r.scenario}__{matcher}.csv"))
            for target, (kind, _, cols) in tables.items():
                if kind == "base":
                    continue
                for source in tables:
                    if source == target:
                        continue
                    label = (r.family, r.scenario, source, target) in true_edges
                    for c in cols:
                        rows.append((r.family, r.scenario, matcher, source, target, label, c,
                                     str(c).strip().lower() in keys, best.get((target, c, source), 0.0)))
    return pd.DataFrame(rows, columns=["family", "scenario", "matcher", "source", "target", "label",
                                       "attribute", "is_key", "score"])


def inflation(att):
    mean = (att.groupby(["matcher", "label", "is_key"])["score"].mean()
            .unstack(["label", "is_key"]))
    mean.columns = [f"mean_score_{'true' if l else 'false'}_{'key' if k else 'nonkey'}"
                    for l, k in mean.columns]
    high = att[att["score"] > 0.5].groupby(["matcher", "label", "is_key"]).size().unstack(["label", "is_key"])
    total = att.groupby(["matcher", "label", "is_key"]).size().unstack(["label", "is_key"])
    share = (high / total)
    share.columns = [f"share_above_0.5_{'true' if l else 'false'}_{'key' if k else 'nonkey'}"
                     for l, k in share.columns]

    # For each false candidate: is the attribute with the highest score a key?
    pair = ["family", "scenario", "matcher", "source", "target"]
    false = att[~att["label"]]
    top = false.loc[false.groupby(pair)["score"].idxmax()]
    top = top[top["score"] > 0]
    top_key = top.groupby("matcher")["is_key"].mean().rename("false_candidates_top_attr_is_key")
    return pd.concat([mean, share, top_key], axis=1).reset_index()


def effect(overall):
    d = overall[overall["function"].isin(EFFECT_FUNCTIONS)]
    out = d.pivot_table(index=["matcher", "function"], columns="keys",
                        values=["mrr", "auroc", "hits@1"])
    out.columns = [f"{m}_{k}" for m, k in out.columns]
    for m in ("mrr", "auroc", "hits@1"):
        out[f"{m}_gain_schema_vs_all"] = out[f"{m}_schema"] - out[f"{m}_all"]
        out[f"{m}_gain_name_vs_all"] = out[f"{m}_name"] - out[f"{m}_all"]
    return out.reset_index()


def filter_diff(index, keys):
    names = Counter()
    for r in index.itertuples():
        for kind, _, cols in scenario_tables(r.family, r.scenario).values():
            if kind != "base":
                names.update(cols)
    rows = []
    for c, n in names.items():
        by_name, by_schema = is_id(c), str(c).strip().lower() in keys
        if by_name != by_schema:
            rows.append((c, n, "name only" if by_name else "schema only"))
    return (pd.DataFrame(rows, columns=["attribute", "occurrences", "dropped_by"])
            .sort_values(["dropped_by", "occurrences"], ascending=[True, False]))


def main():
    index = pd.read_csv(DATA_ROOT / "index.csv")
    matchers = sorted({p.stem.split("__")[2] for p in SCORES_DIR.glob("*.csv")})
    keys = schema_key_columns()

    att = attribute_rows(index, matchers, keys)
    infl = inflation(att)
    eff = effect(pd.read_csv(RESULTS / "metrics_overall.csv"))
    diff = filter_diff(index, keys)

    infl.round(4).to_csv(RESULTS / "fk_inflation.csv", index=False)
    eff.round(4).to_csv(RESULTS / "fk_effect.csv", index=False)
    diff.to_csv(RESULTS / "fk_filter_diff.csv", index=False)

    pd.set_option("display.width", 200)
    print("Mean best score of T's attributes against S (key = Northwind PK/FK name):")
    cols = [c for c in infl.columns if c.startswith("mean_score")] + ["false_candidates_top_attr_is_key"]
    print(infl[["matcher"] + cols].round(3).to_string(index=False))
    print("\nMRR with keys kept / dropped by name / dropped by schema:")
    print(eff[["matcher", "function", "mrr_all", "mrr_name", "mrr_schema"]].round(3).to_string(index=False))
    print(f"\nAttributes where the two filters disagree: {len(diff)}")
    print(diff.head(20).to_string(index=False))


if __name__ == "__main__":
    main()

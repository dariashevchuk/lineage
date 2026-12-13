"""Step 3: score relation_scores.csv against the ground truth with Hits@N, MRR, AUROC, P/R/F1.

Every (matcher, keys, function) combination of aggregate.py is one variant.

Ranking (Hits@N, MRR): for each true edge S -> T, rank S among all candidate sources of T by
score, "filtered" (T's other true sources are left out, standard for link prediction),
ties counted as the average rank.
AUROC and AP (average precision, the area under the precision-recall curve): all candidate
edges of a group pooled, true edge = 1, everything else = 0. Both are threshold-free.
P/R/F1: an edge is predicted when its calibrated probability p_<function> >= --threshold.

Each metric is computed per scenario, then aggregated per family (mean and standard
deviation over the family's scenarios), and also pooled over all edges of a family / of
everything, as the earlier version of this script did.

Outputs in results/valentine/:
    metrics_by_scenario.csv        one row per variant x scenario
    metrics_by_family.csv          one row per variant x family, <metric>_mean and <metric>_std
    metrics_by_family_pooled.csv   one row per variant x family, all edges pooled
    metrics_overall.csv            one row per variant, all 180 scenarios pooled
    prob_by_family.csv             one row per variant x family (and family "all"): how well the
                                   probabilities fit, with all candidate edges of the family pooled
    python src/valentine_eval/evaluate.py
"""
import argparse
import sys
from pathlib import Path

import pandas as pd
from sklearn.metrics import average_precision_score

sys.path.insert(0, str(Path(__file__).resolve().parent))
from aggregate import DATA_ROOT, load_truth

REPO_ROOT = Path(__file__).resolve().parents[2]
RESULTS = REPO_ROOT / "results" / "valentine"
HITS = (1, 3, 5)
VARIANT = ["matcher", "keys", "function"]
METRICS = [f"hits@{n}" for n in HITS] + ["mrr", "auroc", "ap", "precision", "recall", "f1"]


def to_long(wide):
    """relation_scores.csv (one column per function) -> one row per candidate and function."""
    functions = [c[2:] for c in wide.columns if c.startswith("p_")]
    base = ["family", "scenario", "matcher", "keys", "source", "target", "label"]
    parts = []
    for fn in functions:
        part = wide[base + [fn, f"p_{fn}"]].rename(columns={fn: "score", f"p_{fn}": "prob"})
        parts.append(part.dropna(subset=["score"]).assign(function=fn))
    return pd.concat(parts, ignore_index=True)


def edge_ranks(df):
    """Filtered rank of every true edge among the candidate sources of its target."""
    keys = VARIANT + ["family", "scenario", "target"]
    true = df.loc[df["label"] == 1, keys + ["source", "score"]].reset_index(drop=True)
    true["edge"] = true.index
    false = df.loc[df["label"] == 0, keys + ["score"]]
    m = true.merge(false, on=keys, how="left", suffixes=("", "_f"))
    m["above"] = (m["score_f"] > m["score"]).astype(float)
    m["tie"] = (m["score_f"] == m["score"]).astype(float)
    counts = m.groupby("edge")[["above", "tie"]].sum()
    true["rank"] = 1 + counts["above"] + 0.5 * counts["tie"]
    return true


def auroc(df, groups):
    """Mann-Whitney AUROC per group (average ranks for ties); NaN if a group has one class."""
    d = df[groups + ["score", "label"]].copy()
    d["r"] = d.groupby(groups)["score"].rank(method="average")
    g = d.groupby(groups)
    n1 = g["label"].sum()
    n0 = g["label"].count() - n1
    r1 = d[d["label"] == 1].groupby(groups)["r"].sum().reindex(n1.index, fill_value=0)
    out = (r1 - n1 * (n1 + 1) / 2) / (n1 * n0)
    return out.where((n1 > 0) & (n0 > 0))


def average_precision(df, groups):
    def ap(g):
        return average_precision_score(g["label"], g["score"]) if g["label"].any() else float("nan")
    return df.groupby(groups)[["label", "score"]].apply(ap)


def metrics(df, ranks, groups, threshold):
    """One row of metrics per group of `groups`."""
    rk = ranks.groupby(groups)["rank"]
    out = pd.DataFrame({f"hits@{n}": rk.apply(lambda r, n=n: (r <= n).mean()) for n in HITS})
    out["mrr"] = rk.apply(lambda r: (1 / r).mean())
    out = out.reindex(df.groupby(groups).size().index)
    out["auroc"] = auroc(df, groups)
    out["ap"] = average_precision(df, groups)

    d = df.assign(pred=df["prob"] >= threshold)
    d["tp"] = d["pred"] & (d["label"] == 1)
    d["fp"] = d["pred"] & (d["label"] == 0)
    d["fn"] = ~d["pred"] & (d["label"] == 1)
    c = d.groupby(groups)[["tp", "fp", "fn"]].sum()
    out["precision"] = (c["tp"] / (c["tp"] + c["fp"])).where(c["tp"] + c["fp"] > 0)
    out["recall"] = (c["tp"] / (c["tp"] + c["fn"])).where(c["tp"] + c["fn"] > 0)
    out["f1"] = (2 * c["tp"] / (2 * c["tp"] + c["fp"] + c["fn"])).where(c["tp"] + c["fn"] > 0)
    out["true_edges"] = rk.size().reindex(out.index, fill_value=0)
    out["candidates"] = df.groupby(groups).size()
    return out.reset_index()


def probability_fit(df, groups):
    """Per group: mean probability of true and of false sources, share of true candidates, Brier."""
    d = df.assign(sq_err=(df["prob"] - df["label"]) ** 2,
                  p_true=df["prob"].where(df["label"] == 1),
                  p_false=df["prob"].where(df["label"] == 0))
    g = d.groupby(groups)
    out = pd.DataFrame({
        "p_true_sources": g["p_true"].mean(),
        "p_false_sources": g["p_false"].mean(),
        "share_true": g["label"].mean(),
        "mean_p": g["prob"].mean(),
        "brier": g["sq_err"].mean(),
        "true_edges": g["label"].sum(),
        "candidates": g.size(),
    })
    out.insert(2, "gap", out["p_true_sources"] - out["p_false_sources"])
    out.insert(5, "calibration_error", out["mean_p"] - out["share_true"])
    return out.reset_index()


def family_mean_std(by_scenario):
    g = by_scenario.groupby(VARIANT + ["family"])
    out = g[METRICS].agg(["mean", "std"])
    out.columns = [f"{m}_{s}" for m, s in out.columns]
    out.insert(0, "scenarios", g.size())
    out["true_edges"] = g["true_edges"].sum()
    return out.reset_index()


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--threshold", type=float, default=0.5, help="probability for P/R/F1")
    args = ap.parse_args()

    wide = pd.read_csv(RESULTS / "relation_scores.csv")
    df = to_long(wide)
    ranks = edge_ranks(df)

    by_scenario = metrics(df, ranks, VARIANT + ["family", "scenario"], args.threshold)
    by_family = family_mean_std(by_scenario)
    pooled = metrics(df, ranks, VARIANT + ["family"], args.threshold)
    overall = metrics(df, ranks, VARIANT, args.threshold)
    prob_fit = pd.concat([probability_fit(df, VARIANT + ["family"]),
                          probability_fit(df.assign(family="all"), VARIANT + ["family"])])

    by_scenario.round(4).to_csv(RESULTS / "metrics_by_scenario.csv", index=False)
    by_family.round(4).to_csv(RESULTS / "metrics_by_family.csv", index=False)
    pooled.round(4).to_csv(RESULTS / "metrics_by_family_pooled.csv", index=False)
    overall.round(4).to_csv(RESULTS / "metrics_overall.csv", index=False)
    prob_fit.round(4).to_csv(RESULTS / "prob_by_family.csv", index=False)

    truth = load_truth(pd.read_csv(DATA_ROOT / "index.csv"))
    evaluable = int(wide.groupby(["matcher", "keys"])["label"].sum().iloc[0])
    print(f"true edges: {len(truth)}, evaluable: {evaluable}, "
          f"skipped (empty tables): {len(truth) - evaluable}")
    print(f"{df['function'].nunique()} functions, {len(overall)} variants")
    best = overall.sort_values("mrr", ascending=False).groupby("matcher").head(3)
    print("Top 3 variants per matcher by MRR (all scenarios pooled):")
    print(best[VARIANT + ["hits@1", "hits@3", "mrr", "auroc", "ap"]].round(3).to_string(index=False))


if __name__ == "__main__":
    main()

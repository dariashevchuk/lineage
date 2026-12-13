"""Step 3: score predictions.csv against ground_truth.csv with Hits@N, MRR, AUROC (+ P/R/F1).

Ranking (Hits@N, MRR): for each true edge A -> B, rank A among all candidate parents of B
by score, "filtered" (B's other true parents are left out, standard for link prediction),
ties counted as the average rank.
AUROC: all candidate edges of a group pooled, true edge = 1, everything else = 0.
P/R/F1: an edge is predicted when its score >= --edge-threshold.

Output: results/valentine/metrics_by_family.csv, metrics_overall.csv
    python src/valentine_eval/evaluate.py
"""
import argparse
from pathlib import Path

import pandas as pd
from sklearn.metrics import roc_auc_score

REPO_ROOT = Path(__file__).resolve().parents[2]
DATA_ROOT = REPO_ROOT / "datasets" / "valentine"
RESULTS = REPO_ROOT / "results" / "valentine"
VARIANTS = {"score_r1": "rule 1", "score_r12": "rules 1+2", "score_r123": "rules 1+2+3"}
HITS = (1, 3, 5)


def load_truth(index):
    frames = []
    for r in index.itertuples():
        g = pd.read_csv(DATA_ROOT / r.family / f"scenario{r.scenario}" / "ground_truth.csv")
        g["family"], g["scenario"] = r.family, r.scenario
        frames.append(g[["family", "scenario", "source", "target"]])
    return pd.concat(frames, ignore_index=True)


def ranks(group, col):
    """Filtered rank of each true edge in one (scenario, matcher, target) group."""
    out = []
    true = group[group["label"] == 1]
    false_scores = group.loc[group["label"] == 0, col].to_numpy()
    for s in true[col]:
        out.append(1 + (false_scores > s).sum() + 0.5 * (false_scores == s).sum())
    return out


def metrics(df, col, edge_threshold):
    rk = []
    for _, g in df.groupby(["scenario", "target"]):
        if g["label"].any():
            rk.extend(ranks(g, col))
    rk = pd.Series(rk, dtype=float)
    pred = df[col] >= edge_threshold
    tp = int((pred & (df["label"] == 1)).sum())
    fp = int((pred & (df["label"] == 0)).sum())
    fn = int((~pred & (df["label"] == 1)).sum())
    precision = tp / (tp + fp) if tp + fp else 0.0
    recall = tp / (tp + fn) if tp + fn else 0.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    row = {f"hits@{n}": (rk <= n).mean() for n in HITS}
    row.update({
        "mrr": (1 / rk).mean(),
        "auroc": roc_auc_score(df["label"], df[col]) if df["label"].nunique() == 2 else float("nan"),
        "precision": precision, "recall": recall, "f1": f1,
        "true_edges": len(rk), "candidates": len(df),
    })
    return row


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--edge-threshold", type=float, default=0.5)
    args = ap.parse_args()

    index = pd.read_csv(DATA_ROOT / "index.csv")
    pred = pd.read_csv(RESULTS / "predictions.csv")
    truth = load_truth(index)
    truth["label"] = 1

    pred = pred.merge(truth, on=["family", "scenario", "source", "target"], how="left")
    pred["label"] = pred["label"].fillna(0).astype(int)

    # True edges that have no candidate (their table is empty and was skipped).
    keys = ["family", "scenario", "source", "target"]
    truth = truth.merge(pred[["family", "scenario"]].drop_duplicates())   # scored scenarios only
    covered = truth.merge(pred[keys].drop_duplicates(), on=keys, how="inner")
    print(f"true edges: {len(truth)}, evaluable: {len(covered)}, "
          f"skipped (empty tables): {len(truth) - len(covered)}")

    by_family, overall = [], []
    for matcher, mg in pred.groupby("matcher"):
        for col, variant in VARIANTS.items():
            overall.append({"matcher": matcher, "variant": variant,
                            **metrics(mg.assign(scenario=mg["family"] + "/" + mg["scenario"].astype(str)),
                                      col, args.edge_threshold)})
            for family, fg in mg.groupby("family"):
                by_family.append({"matcher": matcher, "variant": variant, "family": family,
                                  **metrics(fg, col, args.edge_threshold)})

    pd.DataFrame(by_family).round(3).to_csv(RESULTS / "metrics_by_family.csv", index=False)
    overall = pd.DataFrame(overall).round(3)
    overall.to_csv(RESULTS / "metrics_overall.csv", index=False)
    print(overall.to_string(index=False))


if __name__ == "__main__":
    main()

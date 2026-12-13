"""Step 5: collect the results into one spreadsheet, results/valentine/lineage_results.xlsx.

Run after aggregate.py, evaluate.py and fk_analysis.py.

Sheets:
    readme         what each sheet and column means
    compare        MRR (mean ± std over the 20 scenarios) per family, one row per variant,
                   plus the pooled overall MRR / AUROC / AP: the aggregation function comparison
    by_family      per family: mean and std of every metric over its scenarios (9 rows per variant)
    overall        all 180 scenarios pooled, one row per variant
    detail         every metric for every scenario and variant
    lineage        P(S is a source of T) for every candidate pair, using the best variant
                   (highest overall MRR) of each matcher, with the rank of S among T's candidates
    prob_by_family how well the probabilities fit per family, for one variant fixed in advance
                   (attr_share, keys kept, see todo.md section 6) and every matcher
    board_example  the whiteboard example from the supervisor meeting
    fk_inflation, fk_effect, fk_filter_diff   the foreign key analysis (fk_analysis.py)

    python src/valentine_eval/report.py
"""
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from aggregate import BOARD_B, aggregate_target
from evaluate import RESULTS, VARIANT

OUT = RESULTS / "lineage_results.xlsx"
FAMILY_ORDER = [f"{t}_{p}_tsf" for t in ("notrans", "linear", "nonlinear") for p in ("sel", "join", "uni")]
# The variant shown in prob_by_family: chosen before looking at the per-family results
# (best function overall, keys kept as decided in todo.md section 6), not the best per family.
PROB_VARIANT = {"keys": "all", "function": "attr_share"}

README = [
    ("Setup", ("For a target relation T and a candidate source S, v = best match score of each of T's "
               "attributes against S (0 if no match). Only T's attributes are used: a restriction of "
               "the hypothesis set. score(T, S) = f(v).")),
    ("Candidates", ("Every ordered pair S -> T where T is a relation the scenario created and S is any "
                    "other relation of the scenario (Northwind or created). Empty relations are skipped.")),
    ("matcher", ("Valentine matcher. coma (schema + instances), cupid and similarity_flooding (schema), "
                 "jaccard and distribution (instances). Instance-based matchers get the real rows.")),
    ("keys", ("all: every attribute of T. name: attributes ending in 'ID' left out. schema: Northwind "
              "primary/foreign key attribute names left out.")),
    ("function", ("sum, mean (= sum / n), count_t<tau> (attributes with score > tau), softprod_t<tau> "
                  "(product of 1 if score > tau else 0.5), sigmoid (1/(1+e^-(sum/n + b)), b = -0.5), "
                  "max, noisy_or (1 - prod(1 - s)), geomean, top2_mean, rules_r1/r12/r123 (rules.py). "
                  "From an LLM brainstorm: median, min, harmonic, power_mean_p2, lse_b5 (soft max), "
                  "logodds (mean logit), cov_mean (mean x share matched), attr_share (each attribute's "
                  "score split among all candidates of T). Definitions: aggregate.py docstring.")),
    ("prob / p_*", ("P(S is a source of T): a logistic regression, 5-fold cross-validated by scenario, "
                    "on the score, the score minus the best score among T's candidates, the rank of S "
                    "among T's candidates and log(number of T's candidates). It never uses the family "
                    "name. Without the three comparisons, the probabilities were too low for join/uni "
                    "families and too high for sel families.")),
    ("prob_by_family", ("p_true_sources / p_false_sources: mean probability given to true / false "
                        "candidates; gap: their difference; share_true: real share of true candidates; "
                        "calibration_error: mean_p - share_true (0 = right on average); brier: mean "
                        "squared error of the probability (lower is better). All candidate edges of "
                        "the family pooled; family 'all' = every scenario.")),
    ("hits@N, mrr", ("Rank of each true source among T's candidates (other true sources left out, ties "
                     "averaged). hits@N = share ranked in the top N; mrr = mean of 1/rank.")),
    ("auroc, ap", ("Threshold-free separation of true from false candidate edges (ROC area, average "
                   "precision = PR area).")),
    ("precision, recall, f1", ("An edge is predicted when prob >= 0.5. True edges are ~12% of the "
                               "candidates, so calibrated probabilities often stay below 0.5.")),
    ("_mean, _std", "Mean and standard deviation over the scenarios of a family."),
]


def board_example():
    sr1, sr2 = [0.0, 1.0, 0.9], [1.0, 0.2, 0.1]   # TR's attributes C1, C2, C3
    rows = [("vector (C1, C2, C3)", ", ".join(map(str, sr1)), ", ".join(map(str, sr2)), "")]
    agg = aggregate_target({"SR1": sr1, "SR2": sr2})
    a1, a2 = agg["SR1"], agg["SR2"]
    for fn in a1:
        a, b = round(a1[fn], 4), round(a2[fn], 4)
        rows.append((fn, a, b, "SR1" if a > b else "SR2" if b > a else "tie"))
    rows.append((f"(sigmoid: w = 1/3, b = {BOARD_B})", "", "", ""))
    return pd.DataFrame(rows, columns=["function", "SR1", "SR2", "picks"])


def compare(by_family, overall):
    d = by_family.copy()
    d["cell"] = d["mrr_mean"].map("{:.3f}".format) + " ± " + d["mrr_std"].fillna(0).map("{:.3f}".format)
    out = d.pivot_table(index=VARIANT, columns="family", values="cell", aggfunc="first")
    out = out[[f for f in FAMILY_ORDER if f in out.columns]]
    out.columns = [f"mrr {f}" for f in out.columns]
    pooled = overall.set_index(VARIANT)[["mrr", "hits@1", "auroc", "ap"]].add_prefix("overall ")
    return out.join(pooled).sort_values(["matcher", "overall mrr"], ascending=[True, False]).reset_index()


def lineage(overall, scores):
    best = overall.sort_values("mrr", ascending=False).groupby("matcher").head(1)
    parts = []
    for b in best.itertuples():
        d = scores[(scores["matcher"] == b.matcher) & (scores["keys"] == b.keys)]
        d = d[["family", "scenario", "target", "source", "label", "matcher", "keys",
               b.function, f"p_{b.function}"]].rename(columns={b.function: "score", f"p_{b.function}": "prob"})
        d.insert(7, "function", b.function)
        d["rank"] = d.groupby(["family", "scenario", "target"])["score"].rank(ascending=False, method="min")
        parts.append(d)
    out = pd.concat(parts).rename(columns={"label": "is_true_source"})
    out["family"] = pd.Categorical(out["family"], FAMILY_ORDER, ordered=True)
    return out.sort_values(["matcher", "family", "scenario", "target", "rank"])


def prob_by_family(fit):
    d = fit[(fit["keys"] == PROB_VARIANT["keys"]) & (fit["function"] == PROB_VARIANT["function"])].copy()
    d["family"] = pd.Categorical(d["family"], FAMILY_ORDER + ["all"], ordered=True)
    return d.sort_values(["matcher", "family"]).reset_index(drop=True)


def main():
    by_family = pd.read_csv(RESULTS / "metrics_by_family.csv")
    overall = pd.read_csv(RESULTS / "metrics_overall.csv")
    detail = pd.read_csv(RESULTS / "metrics_by_scenario.csv")
    scores = pd.read_csv(RESULTS / "relation_scores.csv")
    fit = pd.read_csv(RESULTS / "prob_by_family.csv")

    sheets = {
        "readme": pd.DataFrame(README, columns=["item", "meaning"]),
        "compare": compare(by_family, overall),
        "by_family": by_family,
        "overall": overall,
        "detail": detail,
        "lineage": lineage(overall, scores),
        "prob_by_family": prob_by_family(fit),
        "board_example": board_example(),
    }
    for name in ("fk_inflation", "fk_effect", "fk_filter_diff"):
        path = RESULTS / f"{name}.csv"
        if path.exists():
            sheets[name] = pd.read_csv(path)

    with pd.ExcelWriter(OUT, engine="openpyxl") as xl:
        for name, df in sheets.items():
            df.round(4).to_excel(xl, sheet_name=name, index=False)
            ws = xl.sheets[name]
            ws.freeze_panes = "A2"
            for col in ws.columns:
                width = max(len(str(c.value)) if c.value is not None else 0 for c in list(col)[:200])
                ws.column_dimensions[col[0].column_letter].width = min(max(width + 2, 8), 80)
    print(f"{OUT.relative_to(RESULTS.parents[1])}: " +
          ", ".join(f"{n} ({len(d)} rows)" for n, d in sheets.items()))


if __name__ == "__main__":
    main()
